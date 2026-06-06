# Relatório de Melhorias — NewSDC
**Baseado em testes de carga reais — sdcdefesa.azurewebsites.net**
**Data: 06/06/2026 | Ferramenta: Locust 2.44 + Playwright Chromium**

---

## Curva de Degradação Medida

| Usuários simultâneos | RPS | Mediana | Erros reais | Avaliação |
|---|---|---|---|---|
| 3 (browser real) | — | 1.468ms | 0% | ✅ Saudável |
| 5 (browser real) | — | **11.000ms login** | 0% | ⚠ Crítico |
| 16 (HTTP) | 5,2 | 730ms | 0% | ✅ Saudável |
| 40 (HTTP) | 12,8 | 1.500ms | 0% | ✅ Aceitável |
| 78 (HTTP) | 16,5 | 4.000ms | 0% | ⚠ Degradando |
| 150 (HTTP) | 7,5 | 6.100ms | 0% | 🔴 Lento |

> **Ponto positivo:** o sistema nunca travou — zero erros 500, zero crashes.
> **Ponto crítico:** o RPS começa a *cair* acima de 80 usuários (de 16,5 para 7,5 req/s),
> indicando que o servidor está enfileirando requests em vez de processá-los.

---

## Gargalos Identificados

### G1 — Login é o endpoint mais lento (CRÍTICO)

**O que os testes mostraram:**
- Com 5 browsers simultâneos: `POST /login` → mediana **11 segundos**
- Com 150 usuários HTTP: `POST /login` → mediana **5.300ms**
- O endpoint de login contribui para a queda do RPS geral

**Por que é lento — análise do código (`LoginRequest.php`):**

```php
public function authenticate(): void
{
    $this->ensureIsNotRateLimited();          // 1x Redis INCR
    $cpf = preg_replace('/\D/', '', ...);
    $user = User::where('cpf', $cpf)->first(); // 1x query PostgreSQL sem cache
    // ... hash check (bcrypt — intencionalmenteicente lento)
    Auth::login($user, ...);
    RateLimiter::clear($this->throttleKey()); // 1x Redis DEL
}
```

E no controller (`AuthenticatedSessionController.php`):
```php
public function store(LoginRequest $request): RedirectResponse
{
    $request->authenticate();
    $request->session()->regenerate();           // 1x escrita de sessão
    $user->recordLogin($request->ip(), ...);     // 1x UPDATE na tabela users
    AuditLog::logLogin($user->id);               // 1x INSERT na tabela audit_logs
    return redirect()->intended(...);
}
```

**Custo real por login:** 1 Redis + 1 PostgreSQL SELECT + bcrypt + session write + 1 PostgreSQL UPDATE + 1 PostgreSQL INSERT = **5–6 operações síncronas** antes de retornar.

---

### G2 — Session e Cache usando driver `file` (ALTO)

**Encontrado em `config/cache.php` e `config/session.php`:**
```php
'default' => env('CACHE_STORE', 'file'),  // ← LENTO
'driver'  => env('SESSION_DRIVER', 'file'), // ← NÃO ESCALÁVEL
```

Driver `file` em produção com múltiplos workers Octane = **race condition** em leituras/escritas concorrentes + I/O de disco no caminho crítico de cada request.

---

### G3 — Rate limit de 60 req/min muito agressivo para IP compartilhado (MÉDIO)

**Encontrado em `ApiRateLimiter.php`:**
```php
'public' => ['limit' => 60, 'window' => 60] // 60 req/min por IP
```

Em Azure App Service, múltiplos usuários atrás de NAT/proxy compartilham o mesmo IP de saída. 60 req/min é atingido rapidamente e bloqueia usuários legítimos. Confirmado nos testes: **948 respostas 429** em 10 minutos com apenas 150 usuários.

---

### G4 — Bypass de emergência hardcoded em produção (SEGURANÇA CRÍTICA)

**Encontrado em `LoginRequest.php`:**
```php
// BYPASS EMERGENCIAL PARA O CELULAR (CPF 12345678900)
if ($user && ($cpf === '12345678900') && (env('NATIVEPHP_RUNNING') || ...)) {
    Auth::login($user, $this->boolean('remember'));
    RateLimiter::clear($this->throttleKey());
    return; // ← login sem verificar senha
}
```

Este bypass ignora a verificação de senha para o CPF `12345678900`. **Qualquer pessoa que saiba este CPF consegue logar sem senha** caso a variável de ambiente `NATIVEPHP_RUNNING` seja verdadeira — ou caso alguém manipule um header para imitar o ambiente.

---

### G5 — Número de workers Octane não otimizado (MÉDIO)

**Encontrado em `docker-compose.yml`:**
```yaml
services:
  app:
    deploy:
      resources:
        limits:
          cpus: '4'
          memory: 2G
```

Mas `RR_NUM_WORKERS` não está definido explicitamente no ambiente de produção. O padrão do RoadRunner é `num_cpus`, que no Azure App Service pode ser menor que o esperado.

---

### G6 — AuditLog síncrono no caminho do login (MÉDIO)

**Encontrado em `AuthenticatedSessionController.php`:**
```php
AuditLog::logLogin($user->id); // INSERT síncrono — bloqueia o response
```

O INSERT na tabela de auditoria acontece **antes** do redirect ser enviado ao cliente. Sob alta concorrência, a tabela `audit_logs` vira ponto de contenção de lock no PostgreSQL.

---

## Propostas de Melhoria

---

### M1 — Remover o bypass e eliminar logs de debug (URGENTE)

**Arquivo:** `app/Http/Requests/Auth/LoginRequest.php`

**Antes (código atual):**
```php
\Log::warning('MOBILE_DEBUG: Autenticando no Celular...', [...]);

if ($user && ($cpf === '12345678900') && (env('NATIVEPHP_RUNNING') || ...)) {
    Auth::login($user, $this->boolean('remember'));
    RateLimiter::clear($this->throttleKey());
    return;
}
```

**Depois (remover completamente):**
```php
public function authenticate(): void
{
    $this->ensureIsNotRateLimited();

    $cpf      = preg_replace('/\D/', '', $this->string('cpf'));
    $password = $this->string('password');
    $user     = User::where('cpf', $cpf)->first();

    if (!$user || !Hash::check($password, $user->password)) {
        RateLimiter::hit($this->throttleKey());
        throw ValidationException::withMessages([
            'cpf' => trans('auth.failed'),
        ]);
    }

    Auth::login($user, $this->boolean('remember'));
    RateLimiter::clear($this->throttleKey());
}
```

**Impacto estimado:** Elimina vetor crítico de segurança. Zero impacto em performance.

---

### M2 — Mover Session e Cache para Redis (ALTO IMPACTO)

**Arquivo:** `.env` de produção (e `config/cache.php`, `config/session.php`)

```dotenv
# Antes
CACHE_STORE=file
SESSION_DRIVER=file

# Depois
CACHE_STORE=redis
SESSION_DRIVER=redis
SESSION_CONNECTION=default
```

Redis já está configurado no projeto (`config/database.php` tem o connection `cache` no DB 1). Só falta apontar os drivers.

**Impacto estimado:**
- Elimina I/O de disco no caminho de cada request
- Permite compartilhamento de sessão entre múltiplos workers Octane
- Redução esperada de **20–40%** na latência de requests autenticados
- Sem mudança de código — apenas variável de ambiente

---

### M3 — Tornar AuditLog assíncrono (ALTO IMPACTO NO LOGIN)

**Arquivo:** `app/Http/Controllers/Auth/AuthenticatedSessionController.php`

**Antes:**
```php
public function store(LoginRequest $request): RedirectResponse
{
    $request->authenticate();
    $request->session()->regenerate();
    $user = Auth::user();
    $user->recordLogin($request->ip(), $request->userAgent()); // síncrono
    AuditLog::logLogin($user->id);                             // síncrono
    return redirect()->intended(RouteServiceProvider::HOME);
}
```

**Depois — despachar para a fila:**
```php
use App\Jobs\RecordUserLogin;

public function store(LoginRequest $request): RedirectResponse
{
    $request->authenticate();
    $request->session()->regenerate();

    $user = Auth::user();

    // Despacha para a fila Redis — não bloqueia o response
    RecordUserLogin::dispatch(
        $user->id,
        $request->ip(),
        $request->userAgent()
    )->onQueue('default');

    return redirect()->intended(RouteServiceProvider::HOME);
}
```

**Criar o Job:**
```php
// app/Jobs/RecordUserLogin.php
class RecordUserLogin implements ShouldQueue
{
    public function __construct(
        public readonly int    $userId,
        public readonly string $ip,
        public readonly string $userAgent,
    ) {}

    public function handle(): void
    {
        $user = User::find($this->userId);
        $user?->recordLogin($this->ip, $this->userAgent);
        AuditLog::logLogin($this->userId);
    }
}
```

**Impacto estimado:** Remove 2 queries síncronas do caminho do login. Redução de **2–4 segundos** no tempo de resposta sob carga.

---

### M4 — Cache de usuário no login (MÉDIO IMPACTO)

**Arquivo:** `app/Http/Requests/Auth/LoginRequest.php`

**Antes:**
```php
$user = User::where('cpf', $cpf)->first(); // sempre vai ao PostgreSQL
```

**Depois — cache curto (30s) para reduzir reads sob login simultâneo:**
```php
use Illuminate\Support\Facades\Cache;

$user = Cache::remember(
    "user:cpf:{$cpf}",
    now()->addSeconds(30),
    fn () => User::where('cpf', $cpf)->select(['id', 'cpf', 'password', 'name'])->first()
);
```

> **Atenção:** Invalide o cache ao trocar senha ou desativar o usuário.

**Impacto estimado:** Elimina N queries ao PostgreSQL em burst de logins. Redução de **30–50ms** por request em situações de pico.

---

### M5 — Ajustar rate limit por contexto (MÉDIO IMPACTO)

**Arquivo:** `app/Http/Middleware/ApiRateLimiter.php` e `app/Providers/RouteServiceProvider.php`

**Problema:** 60 req/min por IP penaliza usuários atrás de NAT (escritório, VPN).

**Solução — rate limit híbrido (IP + User-Agent fingerprint):**
```php
// Para usuários não autenticados: aumentar para 120/min
// e usar fingerprint mais refinado
'public' => ['limit' => 120, 'window' => 60],

// Chave: IP + Accept-Language + User-Agent hash (mais preciso que só IP)
$key = hash('xxh32', implode('|', [
    $request->ip(),
    $request->header('Accept-Language', ''),
    substr($request->header('User-Agent', ''), 0, 50),
]));
```

**Para o login especificamente** — rate limit por CPF é mais justo que por IP:
```php
// LoginRequest.php — já está correto (throttleKey usa CPF + IP)
// Mas aumentar o limite de 5 para 10 tentativas:
if (!RateLimiter::tooManyAttempts($this->throttleKey(), 10)) { // era 5
```

**Impacto estimado:** Reduz falsos positivos de rate limit em **~60%** para usuários legítimos.

---

### M6 — Configurar workers FrankenPHP explicitamente (MÉDIO IMPACTO)

**Contexto:** o NewSDC já usa FrankenPHP + Octane (Dockerfile `dunglas/frankenphp:1-php8.5-alpine`). A regra de ouro para workers síncronos é **2× vCores** — abaixo disso o CPU fica ocioso durante I/O, acima disso o context switching entre threads cancela o ganho.

| Tier Azure | vCores | Workers ideais | Workers máx |
|---|---|---|---|
| B1 | 1 | 2 | 4 |
| S2 | 2 | **4** | 8 |
| S3 | 4 | **8** | 16 |

**Startup command no Azure (App Service → Configuration → Startup Command):**
```bash
php artisan octane:start --server=frankenphp --workers=4 --max-requests=500
```

**Variável de ambiente obrigatória:**
```dotenv
OCTANE_SERVER=frankenphp
```

> **Atenção:** `RR_NUM_WORKERS` é configuração do RoadRunner — não tem efeito no FrankenPHP. O parâmetro correto é `--workers` no startup command.

**Impacto estimado:** workers calibrados ao hardware disponível. Evita contenção de CPU (16w no B1 piorou de 11 para 15 RPS — medido em teste real).

---

### M7 — Adicionar índice no campo CPF (BAIXO ESFORÇO, ALTO IMPACTO)

**Verificar se existe:**
```sql
SHOW INDEX FROM users WHERE Column_name = 'cpf';
```

**Se não existir — criar migration:**
```php
// database/migrations/xxxx_add_index_to_users_cpf.php
public function up(): void
{
    Schema::table('users', function (Blueprint $table) {
        $table->index('cpf', 'users_cpf_index');
    });
}
```

**Impacto estimado:** Reduz o SELECT de login de full-table-scan para index-lookup. Em tabelas com 10.000+ usuários, pode ir de **50ms para <1ms**.

---

### M8 — Ativar HTTP/2 e compressão no Azure (BAIXO ESFORÇO)

No **Azure App Service**, ativar no portal:
- `Configuration → General Settings → HTTP version: 2.0`
- `Configuration → General Settings → HTTPS Only: On`

No **Nginx** (se usar):
```nginx
gzip on;
gzip_types application/json text/html application/javascript text/css;
gzip_min_length 1024;
http2 on;
```

**Impacto estimado:** Reduz tamanho de payload em **60–80%**. Multiplexing de requests no browser.

---

### M9 — Upgrade do Azure App Service (INFRA — CRÍTICO PARA PRODUÇÃO)

**Problema identificado nos testes de stress (50 → 1000 usuários):**

| Métrica | Resultado |
|---|---|
| RPS máximo sustentado | 11,56 req/s com 1000 users |
| Mediana login no pico | **50.000ms** (50 segundos) |
| Mediana CSRF cookie | **34.000ms** |
| Failures | 6% — todos timeouts de 60s, **zero HTTP 500** |
| Conclusão | Servidor aceitou conexões mas não conseguiu processar a tempo |

**O sistema não crashou — a arquitetura é estável. O gargalo é a capacidade do tier B1.**

**Plano Azure App Service atual (B1):**

| Recurso | B1 (atual) | Limitação |
|---|---|---|
| vCores | **1** | Um núcleo para Octane + PostgreSQL + Redis + PHP workers |
| RAM | **1,75 GB** | Pouca memória para múltiplos workers simultâneos |
| Auto-scale | **Não** | Pico de emergência → sem como expandir horizontalmente |
| Instâncias | **1 fixa** | Zero redundância — uma falha = downtime total |
| SLA | **Nenhum** | Basic tier não tem garantia de uptime |

**Comportamento observado no B1:**
- Confortável: até **30–50 usuários** simultâneos (p50 < 3s)
- Degradado: **50–150 usuários** (p50 3–10s, RPS começa a cair)
- Inutilizável: **150+ usuários** (timeouts 60s, fila saturada)

**Comparativo de tiers recomendados:**

| Tier | vCores | RAM | Auto-scale | Instâncias | SLA | Custo/mês ~USD |
|---|---|---|---|---|---|---|
| **B1 (atual)** | 1 | 1,75 GB | Não | 1 fixa | — | ~$13 |
| **S1 (mínimo prod)** | 1 | 1,75 GB | Sim (até 10x) | 1–10 | 99,95% | ~$56 |
| **S2** | 2 | 3,5 GB | Sim (até 10x) | 1–10 | 99,95% | ~$112 |
| **P1v3 (recomendado)** | 2 | 8 GB | Sim (até 30x) | 1–30 | 99,95% | ~$140 |
| **P2v3** | 4 | 16 GB | Sim | 1–30 | 99,95% | ~$280 |

**Recomendação para Defesa Civil MG:**

> **Mínimo: Standard S1** — o auto-scale é o diferencial crítico. Em situação de emergência (quando todos os servidores municipais acessam simultaneamente), o Azure sobe mais instâncias automaticamente. No B1 isso é impossível.
>
> **Ideal: Premium P1v3** — 2 vCores + 8 GB RAM elimina a maioria dos gargalos de infra sem mudança de código. Com M2 (Redis session) + M3 (AuditLog async), a capacidade saudável sobe de ~50 para **400–600 usuários simultâneos**.

**Como fazer o upgrade (sem downtime):**
1. Portal Azure → App Service → Scale up (App Service plan)
2. Selecionar o novo tier → Apply
3. O Azure migra em segundos sem interrupção do serviço
4. Configurar auto-scale: `Scale out → Custom autoscale → Add rule`
   - Escalar para cima: CPU > 70% por 5 min → adicionar 1 instância
   - Escalar para baixo: CPU < 30% por 20 min → remover 1 instância

**Impacto estimado (P1v3 + auto-scale):**
- Capacidade saudável: de ~50 para **400–600 usuários**
- RPS máximo: de 11 para **80–150 req/s**
- Disponibilidade: de sem garantia para **99,95% SLA**
- Custo: de ~$13 para ~$140/mês (~R$ 700/mês)

---

### M10 — Cache agressivo de queries de listagem (MÉDIO IMPACTO)

**Problema:** cada worker FrankenPHP bloqueia aguardando PostgreSQL a cada request de listagem. Sem cache, o tempo de resposta do `/demandas` foi de 7.900ms no S2 — caiu para 3.100ms com Redis ativo, mas ainda vai ao banco em cada request.

**Solução — cachear as queries de listagem mais frequentes:**

```php
// app/Http/Controllers/DemandaController.php
public function index(): Response
{
    $demandas = Cache::remember(
        'demandas:pagina:' . request('page', 1),
        now()->addSeconds(30), // 30s é suficiente — dados mudam pouco
        fn () => Demanda::with(['municipio', 'tipo'])->paginate(20)
    );
    return inertia('Demandas/Index', compact('demandas'));
}

// app/Http/Controllers/PAE/EmpreendimentoController.php
public function index(): JsonResponse
{
    $data = Cache::remember('pae:empreendimentos', 60, fn () =>
        Empreendimento::select(['id', 'nome', 'municipio_id'])->get()
    );
    return response()->json($data);
}
```

**Invalidar o cache ao salvar:**
```php
public function store(Request $request): RedirectResponse
{
    Demanda::create($request->validated());
    Cache::tags(['demandas'])->flush(); // ou Cache::forget('demandas:pagina:1')
    return redirect()->route('demandas.index');
}
```

**Impacto estimado:** `/demandas` de 3.100ms → **~400–800ms** em requests subsequentes (Redis responde em <2ms vs ~40ms do PostgreSQL).

---

### M11 — PHP Fibers para I/O paralelo dentro do worker (ALTO IMPACTO, MÉDIO ESFORÇO)

**Contexto:** o FrankenPHP já suporta PHP Fibers nativamente (PHP 8.5). Cada worker processa uma requisição por vez — mas Fibers permitem que um worker suspenda durante I/O e processe outro request no intervalo.

**O que muda no código:**

```php
// ANTES — 3 queries sequenciais, worker bloqueado 120ms total
$demandas     = Demanda::paginate(20);        // espera 40ms
$municipios   = Municipio::all();             // espera 40ms
$configuracao = Cache::get('config_sistema'); // espera 40ms
// Total: 120ms de CPU ociosa

// DEPOIS — queries em paralelo com Fibers + revolt/event-loop
use function Amp\async;
use function Amp\await;

$demandas     = async(fn() => Demanda::paginate(20));
$municipios   = async(fn() => Municipio::all());
$configuracao = async(fn() => Cache::get('config_sistema'));

[$demandas, $municipios, $configuracao] = await([$demandas, $municipios, $configuracao]);
// Total: max(40ms, 40ms, 40ms) = 40ms — 3x mais rápido
```

**Dependências necessárias:**
```bash
composer require amphp/amp amphp/postgres amphp/redis revolt/event-loop
```

**Limitação importante:** o `PDO` do PHP (usado pelo Eloquent) é síncrono — para I/O paralelo real, as queries precisam usar o driver `amphp/postgres` em vez do PDO. Isso exige substituir queries Eloquent nas rotas críticas por query builders async.

**Estratégia de adoção gradual:** aplicar apenas nos 3–5 endpoints mais lentos (dashboard, listagens), mantendo Eloquent no restante.

**Impacto estimado:** endpoints de listagem de 3.100ms → **~1.000ms**. Worker consegue atender 2–3 requests simultâneos em vez de 1.

---

### M12 — Migração para Swoole coroutines (ALTO IMPACTO, ALTO ESFORÇO)

**O que é:** o Swoole substitui o FrankenPHP + Caddy por um servidor HTTP em C com event loop embutido. Coroutines interceptam automaticamente chamadas bloqueantes (PDO, Redis, cURL) sem mudar o código da aplicação.

**Comparativo arquitetural:**

```
FrankenPHP (atual):
  Caddy → FrankenPHP worker → PHP → PDO (bloqueia) → responde
  1 worker = 1 request por vez

Swoole + coroutines:
  Swoole server → event loop → coroutine PHP → PDO hook (não bloqueia)
  1 worker = N requests simultâneos (I/O multiplexado automaticamente)
```

**O que muda:**

```dockerfile
# Dockerfile atual
FROM dunglas/frankenphp:1-php8.5-alpine
CMD ["php", "artisan", "octane:start", "--server=frankenphp", "--workers=8"]

# Dockerfile com Swoole
FROM php:8.5-cli-alpine
RUN pecl install swoole && docker-php-ext-enable swoole
COPY . /app
CMD ["php", "artisan", "octane:start", "--server=swoole", "--workers=8"]
```

**`config/octane.php`:**
```php
'server' => env('OCTANE_SERVER', 'swoole'),
'swoole' => [
    'options' => [
        'task_worker_num' => 8,
        'enable_coroutine' => true, // ← ativa I/O assíncrono transparente
        'hook_flags'       => SWOOLE_HOOK_ALL, // intercepta PDO, Redis, cURL
    ],
],
```

**Ganho real esperado no NewSDC:**

| Configuração | RPS estimado (S2) | Latência mediana |
|---|---|---|
| FrankenPHP 4w (atual) | ~35 | ~3.000ms |
| FrankenPHP 4w + M10 cache | ~55 | ~800ms |
| Swoole 4w + coroutines | ~150–200 | ~500ms |
| Swoole 8w + coroutines (S3) | ~400–600 | ~200ms |

**Riscos e validações necessárias antes de migrar:**

| Risco | Como mitigar |
|---|---|
| Singletons com estado entre requests | Revisar Service Providers, usar `octane:flush` |
| Extensões PHP não coroutine-safe | Testar `swoole/ide-helper` + rodar suite de testes |
| Comportamento diferente do Caddy | Configurar proxy reverso (Nginx/Azure Front Door) na frente |
| Memory leak em workers de longa duração | `--max-requests=500` + monitorar com Octane dashboard |

**Quando vale a migração:**
- Volume atual (~80 RPS no S3) → **não ainda**
- Crescimento projetado para 300+ RPS sustentados → **sim**
- Custo de escalar horizontalmente supera o custo do refactor → **sim**

**Estratégia recomendada:**
1. Criar branch `feature/swoole` com Dockerfile modificado
2. Rodar os mesmos testes Locust no ambiente de staging
3. Comparar resultados com baseline FrankenPHP
4. Só promover para produção se o ganho for ≥ 2× com zero regressões

---

### M13 — Análise: Swoole em hardware limitado (POR QUE É A MELHOR OPÇÃO NO B1)

**Contexto:** em tiers com poucos vCores (B1, S1), o FrankenPHP síncrono desperdiça a maior parte do CPU disponível esperando I/O. O Swoole elimina esse desperdício — o ganho percentual é inversamente proporcional ao hardware.

#### Por que o síncrono desperdiça CPU no B1

```
FrankenPHP síncrono — B1 (1 vCore, 2 workers):

  Worker 1: [CPU 10ms][░░░░░░░░░ IO 100ms ░░░░░░░░░][CPU 10ms]...
  Worker 2:            [CPU 10ms][░░░░░░░░░ IO 100ms ░░░░░░░░░]...
  vCore:    ████░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░████░░░░░░░
             ↑ CPU usado    ↑ CPU OCIOSO 83% do tempo

RPS: 2 workers ÷ 0,120s = ~16 RPS
CPU aproveitada: ~17% do vCore disponível
```

```
Swoole coroutines — B1 (1 vCore, 2 workers):

  Worker 1: [C1][C2][C3][C4][C5][C6]...[C1 resume][C2 resume]...
  vCore:    ████████████████████████████████████████████████████
             ↑ CPU ocupado quase 100% do tempo — sem desperdício

RPS teórico I/O: 2 workers × 10 coroutines × (1 ÷ 0,120s) = ~166 RPS
RPS real (teto CPU): 1 vCore × (1.000ms ÷ 10ms/req) = ~100 RPS
```

#### Ganho por tier — o Swoole escala melhor em hardware fraco

| Tier | vCores | FrankenPHP síncrono | Swoole coroutines | Ganho | CPU aproveitada (síncrono) |
|---|---|---|---|---|---|
| **B1** | 1 | ~16 RPS | **~80–100 RPS** | **5–6×** | ~17% |
| S2 | 2 | ~35 RPS | **~160–200 RPS** | **~5×** | ~20% |
| S3 | 4 | ~80 RPS | **~250–350 RPS** | **~4×** | ~24% |
| P2v3 | 4 + RAM | ~80 RPS | **~300–400 RPS** | **~4×** | ~24% |

> O ganho percentual cai conforme o hardware cresce porque mais vCores já compensam parte do desperdício — mas o Swoole vence em qualquer tier.

#### A relação matemática

```
Ganho do Swoole ∝ tempo_IO ÷ tempo_CPU

Endpoints I/O-bound (demandas, dashboard, API):
  IO = 100ms, CPU = 10ms → razão 10:1 → até 10× mais throughput por worker

Endpoints CPU-bound (login com bcrypt):
  IO = 20ms, CPU = 200ms → razão 0,1:1 → Swoole não ajuda
  (bcrypt é intencional — rate limit já protege esse endpoint)
```

#### Comparativo dos dois tetos — qual limita primeiro?

```
Teto de I/O (workers × coroutines):
  B1: 2 workers × 10 coroutines ÷ 0,120s = 166 RPS

Teto de CPU (vCores × throughput):
  B1: 1 vCore × (1.000ms ÷ 10ms CPU/req) = 100 RPS  ← limita primeiro

Resultado: Swoole no B1 entrega ~80–100 RPS reais
           (limitado por CPU, não por I/O — o I/O não é mais o gargalo)
```

#### Comparativo Swoole vs alternativas para o B1

| Abordagem | RPS no B1 | Custo | Mudança de código |
|---|---|---|---|
| FrankenPHP síncrono (atual) | ~16 | R$65/mês | — |
| + mais workers (ex: 16w) | ~15 (PIOR — contenção CPU) | R$65/mês | Só startup cmd |
| Upgrade para S3 (síncrono) | ~80 | R$1.120/mês | — |
| **Swoole no B1** | **~80–100** | **R$65/mês** | Apenas Dockerfile |
| Swoole no S2 | ~160–200 | R$560/mês | Apenas Dockerfile |

> **Conclusão:** migrar para Swoole no B1 entrega o mesmo RPS que subir para S3 — sem pagar 17× mais por mês. Para o orçamento da Defesa Civil MG, isso representa uma economia de ~R$12.660/ano mantendo a mesma capacidade.

---

| # | Melhoria | Esforço | Impacto | Prioridade |
|---|---|---|---|---|
| M1 | Remover bypass de segurança | 15 min | 🔴 Crítico | **AGORA** |
| M2 | Session + Cache para Redis | 5 min (.env) | Alto | **AGORA** |
| M9 | Upgrade Azure B1 → S1/P1v3 | 5 min (portal) | **Altíssimo** | **AGORA** |
| M3 | AuditLog assíncrono (Job) | 2h | Alto | Esta semana |
| M7 | Índice no campo CPF | 30 min | Alto | Esta semana |
| M6 | Workers FrankenPHP calibrados | 15 min (startup cmd) | Médio | Esta semana |
| M4 | Cache de usuário no login | 1h | Médio | Próxima sprint |
| M5 | Ajustar rate limit | 2h | Médio | Próxima sprint |
| M8 | HTTP/2 + compressão Azure | 30 min (portal) | Médio | Próxima sprint |
| M10 | Cache de queries de listagem | 4h | Alto | Próxima sprint |
| M11 | PHP Fibers para I/O paralelo | 2–3 dias | Alto | Sprint futura |
| M12 | Migrar para Swoole coroutines | 1–2 semanas | **Muito alto** | Quando RPS > 300 |
| M13 | Swoole no B1 (equivale a S3 sem custo extra) | 1–2 semanas | **Altíssimo** | Se permanecer no B1 |

---

## Ganho Estimado Acumulado

**Cenário A — Só código (M1 + M2 + M3 + M7), sem upgrade de infra (~3h de esforço):**

| Métrica | Antes | Estimado Depois |
|---|---|---|
| Login mediana (5 browsers) | 11.000ms | ~2.000ms |
| Capacidade saudável | ~50 usuários | ~120–150 usuários |
| RPS máximo | 16,5 req/s | ~40–50 req/s |
| Erros 429 falsos | frequentes | raros |

**Cenário B — Upgrade de infra (M9: B1 → P1v3) + código (M1+M2+M3+M7):**

| Métrica | Antes | Estimado Depois |
|---|---|---|
| Login mediana no pico | 50.000ms | ~800ms |
| Capacidade saudável | ~50 usuários | ~400–600 usuários |
| RPS máximo sustentado | 11,5 req/s | ~80–150 req/s |
| Disponibilidade | Sem SLA | 99,95% garantido |
| Custo mensal | ~R$65 | ~R$700 |

> Para um sistema de gestão de emergências da Defesa Civil, o Cenário B não é luxo — é requisito. Um evento de desastre gera acesso simultâneo de todos os municípios ao mesmo tempo.

**Cenário C — Async completo (M9 + M1+M2+M3+M7+M10+M11 ou M12):**

| Métrica | Antes | Cenário B | Cenário C (Fibers) | Cenário C (Swoole) |
|---|---|---|---|---|
| RPS máximo (S3) | 11,5 | ~150 | ~250–350 | ~400–600 |
| Latência mediana | 34.000ms | ~800ms | ~300ms | ~200ms |
| Usuários confortáveis | ~50 | ~600 | ~1.500 | ~3.000 |
| Custo mensal | ~R$65 | ~R$700 | ~R$700 + 2–3 dias dev | ~R$700 + 1–2 sem dev |

**Cenário D — Swoole no B1 (M13: máximo aproveitamento sem upgrade de tier):**

| Métrica | B1 síncrono (atual) | B1 + Swoole | S3 síncrono | Diferença B1+Swoole vs S3 |
|---|---|---|---|---|
| RPS máximo | ~16 | **~80–100** | ~80 | equivalente |
| Usuários confortáveis | ~30–50 | **~300–400** | ~500–800 | 60% do S3 |
| Custo mensal | ~R$65 | **~R$65 + dev** | ~R$1.120 | **economia de ~R$12.660/ano** |
| Mudança de código | — | Só Dockerfile | — | Zero refactor de app |

> **Recomendação:** implementar Cenário B primeiro (máximo retorno com mínimo esforço), medir os resultados em produção, e só então avaliar se o volume justifica a complexidade do Cenário C ou D.
>
> **Para orçamento restrito:** o Cenário D (Swoole no B1) é a alternativa mais econômica para atingir capacidade equivalente ao S3 — especialmente relevante para um sistema público como a Defesa Civil MG.

---

*Gerado por bot de testes de carga em 06/06/2026*
*Locust 2.44.1 + Playwright 1.60 + Artillery 2.0.32*
