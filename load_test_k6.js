import http from "k6/http";
import { check, sleep } from "k6";
import { parseHTML } from "k6/html";

// =====================
// ENV
// =====================
// BASE_URL=http://127.0.0.1:8000
// TEST_EMAIL=test@example.com
// TEST_PASSWORD=12345678
// COURSE_SLUG=python
// SEARCH_Q=python
//
// Optional:
// K6_STAGES='[{"duration":"30s","target":5},{"duration":"1m","target":20},{"duration":"30s","target":0}]'

const BASE_URL = __ENV.BASE_URL || "http://127.0.0.1:8000";
const TEST_EMAIL = __ENV.TEST_EMAIL || "";
const TEST_PASSWORD = __ENV.TEST_PASSWORD || "";
const COURSE_SLUG = __ENV.COURSE_SLUG || "python";
const SEARCH_Q = __ENV.SEARCH_Q || "курс";

export const options = {
  stages: __ENV.K6_STAGES
    ? JSON.parse(__ENV.K6_STAGES)
    : [
        { duration: "20s", target: 5 },
        { duration: "40s", target: 10 },
        { duration: "20s", target: 0 },
      ],
  thresholds: {
    http_req_failed: ["rate<0.05"],
    http_req_duration: ["p(95)<1500"],
  },
};

function getCsrfFromHome(res) {
  const doc = parseHTML(res.body);
  const tokenInput = doc.find('input[name="csrfmiddlewaretoken"]').first();
  return tokenInput ? tokenInput.attr("value") : null;
}

function login() {
  const homeRes = http.get(`${BASE_URL}/`);
  check(homeRes, {
    "GET / == 200": (r) => r.status === 200,
  });

  const csrfToken = getCsrfFromHome(homeRes);
  if (!csrfToken) {
    return { ok: false, reason: "No csrf token on home page" };
  }

  const payload = {
    csrfmiddlewaretoken: csrfToken,
    action: "login",
    email: TEST_EMAIL,
    password: TEST_PASSWORD,
  };

  const loginRes = http.post(`${BASE_URL}/`, payload, {
    headers: {
      "Content-Type": "application/x-www-form-urlencoded",
      Referer: `${BASE_URL}/`,
    },
    redirects: 0,
  });

  const ok = loginRes.status === 302 || loginRes.status === 303;
  return { ok, loginRes };
}

function anonymousFlow() {
  const r1 = http.get(`${BASE_URL}/`);
  check(r1, { "anon home 200": (r) => r.status === 200 });

  const r2 = http.get(`${BASE_URL}/courses/${COURSE_SLUG}/about/`);
  check(r2, {
    "sale page 200/302": (r) => [200, 302].includes(r.status),
  });

  const r3 = http.get(`${BASE_URL}/api/schema/`);
  check(r3, { "api schema 200": (r) => r.status === 200 });
}

function authFlow() {
  if (!TEST_EMAIL || !TEST_PASSWORD) {
    return; 
  }

  const auth = login();
  check(auth, { "login success": (a) => a.ok === true });
  if (!auth.ok) return;

  const rDash = http.get(`${BASE_URL}/app/`);
  check(rDash, { "dashboard 200": (r) => r.status === 200 });

  const rCourse = http.get(`${BASE_URL}/app/courses/${COURSE_SLUG}/`);
  check(rCourse, {
    "course detail 200/302": (r) => [200, 302].includes(r.status),
  });

  const rSearch = http.get(
    `${BASE_URL}/api/search/lessons/?q=${encodeURIComponent(SEARCH_Q)}`
  );
  check(rSearch, {
    "search api 200/403": (r) => [200, 403].includes(r.status),
  });

  const rProfile = http.get(`${BASE_URL}/api/profile/`);
  check(rProfile, {
    "profile api 200": (r) => r.status === 200,
  });

  const rNotes = http.get(`${BASE_URL}/api/notes/`);
  check(rNotes, {
    "notes api 200": (r) => r.status === 200,
  });
}

export default function () {
  if (Math.random() < 0.6) {
    anonymousFlow();
  } else {
    authFlow();
  }
  sleep(Math.random() * 2 + 1);
}
