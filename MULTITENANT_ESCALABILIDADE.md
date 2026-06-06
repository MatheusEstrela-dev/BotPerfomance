# Multi-Tenant — Arquitetura e Plano de Escalabilidade
**NewSDC — sdcdefesa.azurewebsites.net**
**Referência técnica: 06/06/2026**

---

## O que é multi-tenancy para o NewSDC

No contexto da Defesa Civil MG, cada "tenant" é uma organização (Empresa/Secretaria/Município) que compartilha a mesma instalação do sistema mas com **isolamento total de dados**.

```
Tenant A (Defesa Civil MG)     → vê só seus dados
Tenant B (Secretaria Estadual) → vê só seus dados
Tenant C (Município Belo Horizonte) → vê só seus dados

Mesmo banco, mesma aplicação, zero vazamento entre tenants.
```

---

## Os três modelos de multi-tenancy — onde o NewSDC se encaixa

```
Modelo 1 — Row Level (compartilhado)     ← NewSDC hoje (parcial) e recomendado
  Tabela: auditoria_log
  empresa_id = 1  → Tenant A
  empresa_id = 2  → Tenant B
  Isolamento: PostgreSQL RLS
  Custo:      baixo
  Escala até: ~500 tenants

Modelo 2 — Schema Level
  Schema tenant_1.lancamentos
  Schema tenant_2.lancamentos
  Isolamento: search_path por conexão
  Custo:      médio
  Escala até: ~50 tenants (schemas ficam pesados)

Modelo 3 — Database Level
  db_tenant_1, db_tenant_2
  Isolamento: conexão separada por tenant
  Custo:      alto
  Escala até: ilimitado (uma instância PostgreSQL por cliente grande)
```

Para o NewSDC (até 500 municípios/órgãos de MG): **Modelo 1 com RLS** é o correto.

---

## Camada 0 — Fundação: Trait BelongsToTenant

Todo Model que precisa de isolamento herda este trait. É o ponto central de toda a arquitetura.

```php
// app/Concerns/BelongsToTenant.php
namespace App\Concerns;

use Illuminate\Database\Eloquent\Builder;
use Illuminate\Database\Eloquent\Model;
use Illuminate\Support\Facades\Auth;
use App\Models\Tenant;

trait BelongsToTenant
{
    public static function bootBelongsToTenant(): void
    {
        // Injeta empresa_id automaticamente em todo CREATE
        static::creating(function (Model $model) {
            if (empty($model->empresa_id)) {
                $model->empresa_id = TenantContext::empresaId();
            }
        });

        // Filtra por tenant em todo SELECT (global scope)
        static::addGlobalScope('tenant', function (Builder $query) {
            // Admin vê tudo — demais veem só o seu tenant
            if (TenantContext::isAdmin()) return;

            $query->where(
                (new static)->qualifyColumn('empresa_id'),
                TenantContext::empresaId()
            );
        });
    }

    // Relacionamento: todo model pertence a uma empresa (tenant)
    public function empresa(): \Illuminate\Database\Eloquent\Relations\BelongsTo
    {
        return $this->belongsTo(\App\Modules\Organizacao\Models\Empresa::class, 'empresa_id');
    }

    // Escapa o scope para queries admin (ex: relatórios consolidados)
    public static function semFiltroTenant(): Builder
    {
        return static::withoutGlobalScope('tenant');
    }
}
```

```php
// app/Support/TenantContext.php
namespace App\Support;

class TenantContext
{
    private static ?int    $empresaId = null;
    private static bool    $admin     = false;

    public static function set(int $empresaId, bool $isAdmin = false): void
    {
        self::$empresaId = $empresaId;
        self::$admin     = $isAdmin;
    }

    public static function empresaId(): int
    {
        return self::$empresaId ?? throw new \RuntimeException(
            'TenantContext não inicializado. Middleware SetTenantContext aplicado?'
        );
    }

    public static function isAdmin(): bool { return self::$admin; }

    public static function reset(): void
    {
        self::$empresaId = null;
        self::$admin     = false;
    }
}
```

---

## Camada 1 — Middleware: resolve o tenant por request

```php
// app/Http/Middleware/SetTenantContext.php
namespace App\Http\Middleware;

use App\Support\TenantContext;
use Illuminate\Support\Facades\Auth;
use Illuminate\Support\Facades\DB;

class SetTenantContext
{
    public function handle(Request $request, Closure $next): Response
    {
        if (!Auth::check()) return $next($request);

        $user      = Auth::user();
        $empresaId = $this->resolverEmpresaId($user);
        $isAdmin   = $user->hasRole('admin');

        // 1. Contexto na aplicação Laravel
        TenantContext::set($empresaId, $isAdmin);

        // 2. Contexto no PostgreSQL (para RLS funcionar)
        DB::statement("SELECT set_config('app.empresa_id', ?, false)", [$empresaId]);
        DB::statement("SELECT set_config('app.is_admin',   ?, false)", [$isAdmin ? 'true' : 'false']);

        // 3. Namespace Redis isolado por tenant
        Cache::setPrefix("tenant_{$empresaId}:");

        return $next($request);
    }

    private function resolverEmpresaId($user): int
    {
        // Hierarquia de resolução — ajustar conforme modelo de dados do NewSDC
        return $user->empresa_id
            ?? $user->unidadeSeo?->cod_empresa
            ?? $user->cargo?->empresa_id
            ?? throw new \RuntimeException("Usuário {$user->id} sem empresa_id");
    }
}
```

---

## Camada 2 — Models: aplicar BelongsToTenant

```php
// Antes — sem isolamento
class Lancamento extends Model
{
    protected $fillable = ['usuario_id', 'id_subcategoria', 'status', 'horas', ...];
}

// Depois — isolado por tenant automaticamente
class Lancamento extends Model
{
    use BelongsToTenant;

    protected $fillable = ['empresa_id', 'usuario_id', 'id_subcategoria', 'status', 'horas', ...];
}

// Todos os models que precisam de isolamento:
class User            extends Model { use BelongsToTenant; }
class Lancamento      extends Model { use BelongsToTenant; }
class AuditoriaLog    extends Model { use BelongsToTenant; }
class UnidadeSeo      extends Model { use BelongsToTenant; }
class CsvImport       extends Model { use BelongsToTenant; }

// Models globais — NÃO usam o trait (são compartilhados entre tenants)
class Categoria    extends Model { }  // lista de categorias é global
class Subcategoria extends Model { }  // idem
class Cargo        extends Model { }  // pode ser global ou por tenant — decidir
class Empresa      extends Model { }  // É o próprio tenant — sem scope
```

---

## Camada 3 — PostgreSQL RLS: isolamento na camada de storage

O RLS garante que **mesmo se a aplicação tiver um bug**, o banco recuse consultas cross-tenant.

```sql
-- Habilitar RLS em todas as tabelas tenant-aware
ALTER TABLE lancamentos     ENABLE ROW LEVEL SECURITY;
ALTER TABLE users           ENABLE ROW LEVEL SECURITY;
ALTER TABLE auditoria_log   ENABLE ROW LEVEL SECURITY;
ALTER TABLE unidades_seo    ENABLE ROW LEVEL SECURITY;
ALTER TABLE csv_imports     ENABLE ROW LEVEL SECURITY;

-- Política padrão — aplicação usa role 'app_user' (não superuser)
CREATE POLICY tenant_isolation ON lancamentos
    USING (
        empresa_id = current_setting('app.empresa_id', true)::BIGINT
        OR current_setting('app.is_admin', true) = 'true'
    );

-- Aplicar a mesma política em todas as tabelas
CREATE POLICY tenant_isolation ON users         USING (...);
CREATE POLICY tenant_isolation ON auditoria_log USING (...);
CREATE POLICY tenant_isolation ON unidades_seo  USING (...);

-- Role da aplicação — SUJEITA ao RLS (não é superuser)
CREATE ROLE app_user WITH LOGIN PASSWORD 'xxx';
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO app_user;
ALTER TABLE lancamentos FORCE ROW LEVEL SECURITY;

-- Role admin — BYPASS do RLS (só para migrations e relatórios consolidados)
CREATE ROLE app_admin WITH LOGIN PASSWORD 'yyy' BYPASSRLS;
```

```php
// config/database.php — duas conexões: uma normal (RLS ativo), uma admin
'connections' => [
    'pgsql' => [
        // Conexão padrão — role app_user — RLS ativo
        'username' => env('DB_USERNAME'),    // = app_user
        'password' => env('DB_PASSWORD'),
    ],

    'pgsql_admin' => [
        // Conexão admin — bypass RLS — só para migrations e comandos artisan
        'username' => env('DB_ADMIN_USERNAME'),  // = app_admin
        'password' => env('DB_ADMIN_PASSWORD'),
        // Não usar em controllers nunca
    ],
],
```

```php
// database/migrations/xxxx_create_rls_policies.php
public function up(): void
{
    // Migrações sempre usam a conexão admin (bypass RLS)
    DB::connection('pgsql_admin')->statement("
        ALTER TABLE lancamentos ENABLE ROW LEVEL SECURITY;
        ALTER TABLE lancamentos FORCE ROW LEVEL SECURITY;

        CREATE POLICY tenant_isolation ON lancamentos
        AS PERMISSIVE FOR ALL TO app_user
        USING (
            empresa_id = NULLIF(current_setting('app.empresa_id', true), '')::BIGINT
            OR NULLIF(current_setting('app.is_admin', true), '') = 'true'
        )
        WITH CHECK (
            empresa_id = NULLIF(current_setting('app.empresa_id', true), '')::BIGINT
        );
    ");
}
```

---

## Camada 4 — Cache Redis: namespace por tenant

```php
// app/Http/Middleware/SetTenantContext.php — já incluído acima
Cache::setPrefix("tenant_{$empresaId}:");

// Resultado: cada tenant tem seu próprio namespace no Redis
// tenant_1:dashboard:dados   → Empresa A
// tenant_2:dashboard:dados   → Empresa B (não interfere)

// Invalidação por tenant (ex: ao salvar um lançamento)
Cache::flush();  // só limpa o namespace do tenant atual — outros não são afetados
```

```php
// Para Jobs — propagar o tenant para a fila
// app/Jobs/ProcessLancamentoCsvJob.php
class ProcessLancamentoCsvJob implements ShouldQueue
{
    public function __construct(
        private readonly int    $empresaId,
        private readonly string $arquivo,
        private readonly int    $userId,
    ) {}

    public function handle(): void
    {
        // Restaura o contexto do tenant dentro do worker da fila
        TenantContext::set($this->empresaId);
        DB::statement("SELECT set_config('app.empresa_id', ?, false)", [$this->empresaId]);

        // A partir daqui, todos os Eloquent queries são filtrados pelo tenant
        $this->processarCsv();
    }
}

// Ao despachar o job — captura o tenant atual
ProcessLancamentoCsvJob::dispatch(
    empresaId: TenantContext::empresaId(),
    arquivo:   $arquivo,
    userId:    Auth::id(),
);
```

---

## Camada 5 — auditoria_log multi-tenant com expiração em 90 dias

```php
// database/migrations/xxxx_create_auditoria_log_multitenant.php
public function up(): void
{
    DB::connection('pgsql_admin')->statement("
        CREATE TABLE auditoria_log (
            id              BIGSERIAL,
            empresa_id      BIGINT       NOT NULL,
            user_id         BIGINT,
            auditable_type  VARCHAR(255),
            auditable_id    BIGINT,
            evento          VARCHAR(100) NOT NULL,
            dados           JSONB        DEFAULT '{}',
            ip              INET,
            user_agent      TEXT,
            created_at      TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
            expires_at      TIMESTAMPTZ  GENERATED ALWAYS AS
                            (created_at + INTERVAL '90 days') STORED,

            PRIMARY KEY (id, created_at)
        ) PARTITION BY RANGE (created_at)
    ");

    // Índices — herdados por todas as partições
    DB::statement("CREATE INDEX auditoria_empresa_data_idx
        ON auditoria_log (empresa_id, created_at DESC)");
    DB::statement("CREATE INDEX auditoria_user_data_idx
        ON auditoria_log (user_id, created_at DESC)");
    DB::statement("CREATE INDEX auditoria_auditable_idx
        ON auditoria_log (auditable_type, auditable_id)");
    DB::statement("CREATE INDEX auditoria_dados_gin_idx
        ON auditoria_log USING GIN (dados)");

    // RLS
    DB::statement("ALTER TABLE auditoria_log ENABLE ROW LEVEL SECURITY");
    DB::statement("ALTER TABLE auditoria_log FORCE ROW LEVEL SECURITY");
    DB::statement("
        CREATE POLICY tenant_isolation ON auditoria_log
        AS PERMISSIVE FOR ALL TO app_user
        USING (
            empresa_id = NULLIF(current_setting('app.empresa_id', true), '')::BIGINT
            OR NULLIF(current_setting('app.is_admin', true), '') = 'true'
        )
    ");

    // Cria partições iniciais
    for ($i = -1; $i <= 3; $i++) {
        $this->criarParticao(now()->addMonths($i));
    }
}

private function criarParticao(\Carbon\Carbon $mes): void
{
    $nome = 'auditoria_log_' . $mes->format('Y_m');
    $ini  = $mes->copy()->startOfMonth()->toDateString();
    $fim  = $mes->copy()->addMonth()->startOfMonth()->toDateString();

    DB::statement("
        CREATE TABLE IF NOT EXISTS {$nome}
        PARTITION OF auditoria_log
        FOR VALUES FROM ('{$ini}') TO ('{$fim}')
    ");
}
```

```php
// app/Modules/Auditoria/Models/AuditoriaLog.php
class AuditoriaLog extends Model
{
    use BelongsToTenant;

    protected $table = 'auditoria_log';
    public    $timestamps = false;

    protected $casts = [
        'dados'      => 'array',
        'created_at' => 'datetime',
        'expires_at' => 'datetime',
    ];

    // Registra evento — usa o tenant do contexto atual automaticamente
    public static function registrar(string $evento, Model $modelo, array $dados = []): void
    {
        static::create([
            'empresa_id'     => TenantContext::empresaId(),
            'user_id'        => Auth::id(),
            'auditable_type' => get_class($modelo),
            'auditable_id'   => $modelo->getKey(),
            'evento'         => $evento,
            'dados'          => $dados,
            'ip'             => request()->ip(),
            'user_agent'     => substr(request()->userAgent() ?? '', 0, 255),
            'created_at'     => now(),
        ]);
    }
}
```

```php
// app/Console/Commands/AuditoriaManutencao.php
class AuditoriaManutencao extends Command
{
    protected $signature   = 'auditoria:manutencao {--dry-run}';
    protected $description = 'Expira partições > 90 dias, arquiva no blob, cria próxima partição';

    public function handle(): void
    {
        $limite    = now()->subDays(90)->startOfMonth();
        $particoes = $this->particoesAntigas($limite);

        foreach ($particoes as $p) {
            $this->info("Processando: {$p->tablename}");

            if (!$this->option('dry-run')) {
                $this->arquivarNoBlob($p->tablename);

                // DROP instantâneo — sem DELETE linha a linha
                DB::connection('pgsql_admin')->statement(
                    "DROP TABLE IF EXISTS {$p->tablename}"
                );

                $this->info("  ✓ Dropada e arquivada.");
            } else {
                $this->warn("  [dry-run] Arquivaria: {$p->tablename}");
            }
        }

        // Cria partição do mês seguinte antecipadamente
        $this->criarParticaoFutura();
        $this->info('✓ Manutenção concluída.');
    }

    private function arquivarNoBlob(string $tabela): void
    {
        $path    = "auditoria-arquivo/{$tabela}.jsonl.gz";
        $registros = DB::connection('pgsql_admin')
            ->table($tabela)
            ->orderBy('created_at')
            ->lazy(500)
            ->map(fn($r) => json_encode((array) $r))
            ->implode("\n");

        Storage::disk('azure_cold')->put($path, gzencode($registros));
    }

    private function particoesAntigas(\Carbon\Carbon $limite): \Illuminate\Support\Collection
    {
        return collect(DB::connection('pgsql_admin')->select("
            SELECT tablename FROM pg_tables
            WHERE schemaname = 'public'
              AND tablename LIKE 'auditoria_log_%'
              AND tablename < 'auditoria_log_' || to_char(:limite::date, 'YYYY_MM')
            ORDER BY tablename
        ", ['limite' => $limite->toDateString()]));
    }

    private function criarParticaoFutura(): void
    {
        $mes  = now()->addMonths(2)->startOfMonth();
        $nome = 'auditoria_log_' . $mes->format('Y_m');
        $fim  = $mes->copy()->addMonth()->toDateString();

        DB::connection('pgsql_admin')->statement("
            CREATE TABLE IF NOT EXISTS {$nome}
            PARTITION OF auditoria_log
            FOR VALUES FROM ('{$mes->toDateString()}') TO ('{$fim}')
        ");

        $this->info("  ✓ Partição futura criada: {$nome}");
    }
}
```

```php
// app/Console/Kernel.php
$schedule->command('auditoria:manutencao')
         ->monthlyOn(1, '02:00')
         ->onOneServer()
         ->emailOutputOnFailure(config('mail.ops'));
```

---

## Camada 6 — Novos tenants: onboarding automatizado

```php
// app/Services/TenantProvisioningService.php
class TenantProvisioningService
{
    public function provisionar(array $dados): Empresa
    {
        return DB::transaction(function () use ($dados) {
            // 1. Cria a empresa (tenant)
            $empresa = Empresa::create([
                'razao_social' => $dados['nome'],
                'cnpj'         => $dados['cnpj'],
                'slug'         => Str::slug($dados['nome']),
                'ativo'        => true,
            ]);

            // 2. Cria o usuário admin do tenant
            $admin = User::create([
                'empresa_id' => $empresa->id,
                'name'       => $dados['admin_nome'],
                'email'      => $dados['admin_email'],
                'password'   => Hash::make(Str::random(16)),
            ]);
            $admin->assignRole('admin');

            // 3. Estrutura inicial de dados
            $this->criarUnidadePadrao($empresa);
            $this->criarCargosPadrao($empresa);

            // 4. Notifica o admin com link de primeiro acesso
            $admin->sendPasswordResetNotification(
                app('auth.password.broker')->createToken($admin)
            );

            AuditoriaLog::create([
                'empresa_id' => $empresa->id,
                'user_id'    => null,
                'evento'     => 'tenant.provisionado',
                'dados'      => ['admin_email' => $dados['admin_email']],
                'created_at' => now(),
            ]);

            return $empresa;
        });
    }

    private function criarUnidadePadrao(Empresa $empresa): void
    {
        UnidadeSeo::create([
            'empresa_id'    => $empresa->id,
            'descricao_seo' => 'Unidade Principal',
            'sigla'         => 'PRINCIPAL',
        ]);
    }

    private function criarCargosPadrao(Empresa $empresa): void
    {
        $cargos = ['Coordenador', 'Analista', 'Técnico', 'Auxiliar'];
        foreach ($cargos as $nome) {
            Cargo::create(['empresa_id' => $empresa->id, 'nome_cargo' => $nome]);
        }
    }
}
```

---

## Plano de escalabilidade em fases

### Fase 1 — Fundação (agora, ~2 semanas)

**Objetivo:** isolar dados entre tenants sem mudar a UX.

```
O que fazer:
  ✅ Criar trait BelongsToTenant
  ✅ Criar TenantContext (resolve empresa_id)
  ✅ Criar middleware SetTenantContext
  ✅ Aplicar trait nos Models: User, Lancamento, UnidadeSeo, AuditoriaLog, CsvImport
  ✅ Habilitar RLS no PostgreSQL nas tabelas tenant-aware
  ✅ Duas conexões no config/database.php (app_user + app_admin)
  ✅ Jobs propagando empresa_id

Resultado: mesmo sistema, dados 100% isolados por empresa
Tenants suportados: até ~100 com conforto
```

### Fase 2 — Cache e filas isoladas (~1 semana adicional)

**Objetivo:** evitar que o cache de um tenant afete outro.

```
O que fazer:
  ✅ Redis namespace por tenant (Cache::setPrefix)
  ✅ Jobs com empresa_id explícito
  ✅ Rate limiting por tenant (não só por IP)
  ✅ Auditoria multi-tenant com particionamento + RLS
  ✅ Command de manutenção de 90 dias

Resultado: isolamento completo em todas as camadas
Tenants suportados: até ~500
```

### Fase 3 — Painel de administração global (~3 semanas)

**Objetivo:** visão consolidada para o administrador da plataforma.

```php
// Relatório consolidado — usa conexão admin (bypass RLS)
class RelatorioConsolidadoService
{
    public function porTenant(): Collection
    {
        // Admin global vê todos os tenants
        return Empresa::with([
            'lancamentos' => fn($q) => $q->semFiltroTenant()
                ->selectRaw('empresa_id, COUNT(*) as total, SUM(horas) as horas')
                ->groupBy('empresa_id'),
        ])->get();
    }
}

// Impersonation: admin acessa como um tenant específico
class ImpersonateTenantController extends Controller
{
    public function __invoke(Empresa $empresa): RedirectResponse
    {
        abort_unless(Auth::user()->hasRole('super-admin'), 403);

        session(['impersonating_tenant' => $empresa->id]);
        TenantContext::set($empresa->id, isAdmin: false);

        return redirect()->route('dashboard');
    }
}
```

### Fase 4 — Isolamento de storage (~1 semana)

**Objetivo:** cada tenant com seu próprio espaço no Azure Blob.

```php
// config/filesystems.php — disk dinâmico por tenant
'disks' => [
    'tenant' => [
        'driver'    => 'azure',
        'name'      => env('AZURE_STORAGE_NAME'),
        'key'       => env('AZURE_STORAGE_KEY'),
        'container' => 'tenant-' . TenantContext::empresaId(),  // container separado
    ],
],

// Uso — transparente para o código de negócio
Storage::disk('tenant')->put('csv/import.csv', $conteudo);
// → vai para container 'tenant-42' no Azure Blob
```

### Fase 5 — Schema-level para tenants grandes (opcional, futuro)

Quando um tenant ultrapassa ~10M registros, migrar para schema dedicado:

```sql
-- Criar schema isolado para um tenant específico
CREATE SCHEMA tenant_42;
ALTER TABLE tenant_42.lancamentos SET SCHEMA public;  -- migrar dados

-- Configurar search_path por conexão
SET search_path = tenant_42, shared, public;
```

```php
// config/database.php — conexão com search_path dinâmico
'pgsql_tenant_grande' => [
    'driver'      => 'pgsql',
    'search_path' => 'tenant_' . TenantContext::empresaId() . ', public',
    // RLS não precisa aqui — search_path já isola
],
```

---

## Testes de isolamento — garantir que o RLS funciona

```php
// tests/Feature/TenantIsolationTest.php
class TenantIsolationTest extends TestCase
{
    public function test_usuario_nao_ve_lancamentos_de_outro_tenant(): void
    {
        $tenantA = Empresa::factory()->create();
        $tenantB = Empresa::factory()->create();

        $userA = User::factory()->create(['empresa_id' => $tenantA->id]);
        $userB = User::factory()->create(['empresa_id' => $tenantB->id]);

        $lancamentoA = Lancamento::factory()->create(['empresa_id' => $tenantA->id]);
        $lancamentoB = Lancamento::factory()->create(['empresa_id' => $tenantB->id]);

        // Autenticado como usuário do Tenant A
        $this->actingAs($userA);
        TenantContext::set($tenantA->id);

        $lancamentos = Lancamento::all();

        $this->assertTrue($lancamentos->contains($lancamentoA));
        $this->assertFalse($lancamentos->contains($lancamentoB));  // NUNCA deve aparecer
    }

    public function test_rls_bloqueia_mesmo_com_query_direta(): void
    {
        // Testa que o RLS do PostgreSQL bloqueia mesmo sem o scope Laravel
        $tenantA = Empresa::factory()->create();
        $tenantB = Empresa::factory()->create();

        $userA = User::factory()->create(['empresa_id' => $tenantA->id]);
        Lancamento::factory()->create(['empresa_id' => $tenantB->id]);

        // Configura contexto como Tenant A
        DB::statement("SELECT set_config('app.empresa_id', ?, false)", [$tenantA->id]);

        // Tenta acessar SEM o global scope Laravel (bypass de app)
        $resultado = DB::table('lancamentos')
            ->where('empresa_id', $tenantB->id)  // tenta cross-tenant
            ->get();

        // RLS do PostgreSQL deve retornar vazio
        $this->assertEmpty($resultado);
    }

    public function test_job_propaga_tenant_corretamente(): void
    {
        $tenantA = Empresa::factory()->create();
        Queue::fake();

        TenantContext::set($tenantA->id);
        ProcessLancamentoCsvJob::dispatch(
            empresaId: TenantContext::empresaId(),
            arquivo:   'test.csv',
            userId:    1,
        );

        Queue::assertPushed(ProcessLancamentoCsvJob::class, function ($job) use ($tenantA) {
            return $job->empresaId === $tenantA->id;
        });
    }

    public function test_auditoria_90_dias_expira(): void
    {
        $empresa = Empresa::factory()->create();

        // Cria log com 91 dias de idade
        AuditoriaLog::create([
            'empresa_id' => $empresa->id,
            'evento'     => 'test.evento',
            'dados'      => [],
            'created_at' => now()->subDays(91),
        ]);

        $this->artisan('auditoria:manutencao');

        // Partição antiga deve ter sido dropada
        $partitions = DB::select("
            SELECT tablename FROM pg_tables
            WHERE tablename LIKE 'auditoria_log_%'
              AND tablename < 'auditoria_log_' || to_char(NOW() - INTERVAL '90 days', 'YYYY_MM')
        ");

        $this->assertEmpty($partitions);
    }
}
```

---

## Visão geral da arquitetura multi-tenant

```
Request do Tenant A
        │
        ▼
┌─────────────────────────────────────────────────────────────┐
│  SetTenantContext Middleware                                 │
│    TenantContext::set(empresa_id=42)                        │
│    DB::statement("SET app.empresa_id = 42")                 │
│    Cache::setPrefix("tenant_42:")                           │
└────────────────────────┬────────────────────────────────────┘
                         │
        ┌────────────────┼────────────────┐
        ▼                ▼                ▼
  ┌──────────┐    ┌──────────┐    ┌──────────────┐
  │ Eloquent │    │  Cache   │    │    Queue     │
  │  Model   │    │  Redis   │    │     Job      │
  │          │    │          │    │              │
  │ Global   │    │ Prefix:  │    │ empresa_id   │
  │ Scope    │    │ tenant_42│    │ propagado    │
  │ empresa  │    │          │    │ explícito    │
  │ _id=42   │    └──────────┘    └──────────────┘
  └────┬─────┘
       │
       ▼
┌─────────────────────────────────────────────────────────────┐
│  PostgreSQL RLS                                             │
│                                                             │
│  POLICY tenant_isolation:                                   │
│    USING (empresa_id = current_setting('app.empresa_id'))   │
│                                                             │
│  → Tenant A só vê empresa_id = 42                          │
│  → Mesmo com SQL direto — RLS bloqueia no storage          │
└─────────────────────────────────────────────────────────────┘

Auditoria multi-tenant (90 dias):
  auditoria_log_2026_04 → DROP em julho → blob Azure cold storage
  auditoria_log_2026_05 → ativa
  auditoria_log_2026_06 → ativa (atual)
  auditoria_log_2026_07 → criada antecipadamente
  RLS: empresa_id=42 só vê seus próprios logs
```

---

## Resumo das fases

| Fase | O que entrega | Esforço | Tenants suportados |
|---|---|---|---|
| **1 — Fundação** | BelongsToTenant + RLS + Middleware | 2 semanas | até 100 |
| **2 — Cache/Filas** | Redis isolado + Jobs + Auditoria 90d | +1 semana | até 500 |
| **3 — Admin global** | Painel consolidado + Impersonation | +3 semanas | até 500 |
| **4 — Storage** | Azure Blob por tenant | +1 semana | até 500 |
| **5 — Schema-level** | Schema PostgreSQL por tenant grande | Futuro | ilimitado |

> **Para o NewSDC (municípios e órgãos de MG):** Fases 1 e 2 cobrem a necessidade real. Fase 3 é necessária para o gestor estadual ver tudo consolidado. Fases 4 e 5 são para escala além de 500 tenants — improvável no horizonte atual.

---

*Referência técnica: 06/06/2026*
*Stack: Laravel 12 + PostgreSQL RLS + Redis + FrankenPHP/Swoole | Azure App Service*
*Codebase: pmv-ads-2026-1-e5-proj-empext-t3-plataforma-de-controle-treinamentos-smc*
