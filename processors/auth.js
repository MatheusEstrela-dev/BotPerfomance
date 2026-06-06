'use strict';

require('dotenv').config({ path: require('path').join(__dirname, '..', '.env') });

const USER = process.env.TEST_USER;
const PASSWORD = process.env.TEST_PASSWORD;

// Extrai o CSRF token do cookie 'XSRF-TOKEN' retornado pelo Laravel
function extractCsrfFromCookie(cookies) {
  if (!cookies) return null;
  const list = Array.isArray(cookies) ? cookies : [cookies];
  for (const cookie of list) {
    const match = String(cookie).match(/XSRF-TOKEN=([^;]+)/);
    if (match) return decodeURIComponent(match[1]);
  }
  return null;
}

// Passo 1: inicializa variáveis antes do login (Artillery 2.x: async sem done)
async function fetchCsrfToken(context, events) {
  context.vars.csrfToken = null;
  context.vars.authToken = null;
}

// Passo 2: captura o CSRF do response de /sanctum/csrf-cookie e guarda no contexto
function captureCsrf(requestParams, response, context, ee, next) {
  const setCookie = response.headers['set-cookie'];
  const csrf = extractCsrfFromCookie(setCookie);
  if (csrf) {
    context.vars.csrfToken = csrf;
  }
  return next();
}

// Passo 3: após o login, extrai o Bearer token do body ou do cookie de sessão
function captureAuthToken(requestParams, response, context, ee, next) {
  try {
    const body = typeof response.body === 'string'
      ? JSON.parse(response.body)
      : response.body;

    if (body && body.token) {
      context.vars.authToken = body.token;
    } else if (body && body.data && body.data.token) {
      context.vars.authToken = body.data.token;
    }

    // Fallback: captura cookie de sessão (auth web padrão do Laravel)
    const setCookie = response.headers['set-cookie'];
    if (setCookie) {
      const list = Array.isArray(setCookie) ? setCookie : [setCookie];
      for (const c of list) {
        const m = String(c).match(/laravel_session=([^;]+)/);
        if (m) {
          context.vars.sessionCookie = `laravel_session=${m[1]}`;
        }
      }
    }

    if (response.statusCode === 200 || response.statusCode === 204) {
      context.vars.loginOk = true;
    } else {
      context.vars.loginOk = false;
      ee.emit('error', `Login falhou: HTTP ${response.statusCode}`);
    }
  } catch (e) {
    context.vars.loginOk = false;
  }
  return next();
}

// Injeta credenciais nas requests de login
// Campo: 'cpf' (não formatado, ex: "12345678900") — confirmado via inspeção do bundle Login-Dlo0UkdB.js
function setLoginBody(requestParams, context, ee, next) {
  requestParams.json = {
    cpf: USER,
    password: PASSWORD,
  };
  if (context.vars.csrfToken) {
    requestParams.headers = requestParams.headers || {};
    requestParams.headers['X-XSRF-TOKEN'] = context.vars.csrfToken;
  }
  return next();
}

// Injeta Authorization header em todas as requests autenticadas
function setAuthHeader(requestParams, context, ee, next) {
  if (context.vars.authToken) {
    requestParams.headers = requestParams.headers || {};
    requestParams.headers['Authorization'] = `Bearer ${context.vars.authToken}`;
  } else if (context.vars.sessionCookie) {
    requestParams.headers = requestParams.headers || {};
    requestParams.headers['Cookie'] = context.vars.sessionCookie;
  }
  return next();
}

// Log de métricas de rate limiting
function logRateLimitHeaders(requestParams, response, context, ee, next) {
  const remaining = response.headers['x-ratelimit-remaining'];
  const retryAfter = response.headers['retry-after'];

  if (response.statusCode === 429) {
    ee.emit('counter', 'rate_limit.hit', 1);
    if (retryAfter) {
      ee.emit('histogram', 'rate_limit.retry_after', parseInt(retryAfter));
    }
  }

  if (remaining !== undefined) {
    ee.emit('histogram', 'rate_limit.remaining', parseInt(remaining));
  }

  return next();
}

module.exports = {
  fetchCsrfToken,
  captureCsrf,
  captureAuthToken,
  setLoginBody,
  setAuthHeader,
  logRateLimitHeaders,
};
