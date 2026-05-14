import http from "k6/http";
import { check, sleep } from "k6";
import { parseHTML } from "k6/html";

const BASE_URL = __ENV.BASE_URL || "http://127.0.0.1:8000";
const TEST_EMAIL = __ENV.TEST_EMAIL || "";
const TEST_PASSWORD = __ENV.TEST_PASSWORD || "";
const COURSE_SLUG = __ENV.COURSE_SLUG || "python";
const SEARCH_Q = __ENV.SEARCH_Q || "курс";

export const options = {
  stages: [
    { duration: "20s", target: 3 },
    { duration: "40s", target: 8 },
    { duration: "20s", target: 0 },
  ],
  thresholds: {
    http_req_failed: ["rate<0.05"],
    http_req_duration: ["p(95)<1800"],
  },
};

function getCsrfFromHome(res) {
  const doc = parseHTML(res.body);
  const tokenInput = doc.find('input[name="csrfmiddlewaretoken"]').first();
  return tokenInput ? tokenInput.attr("value") : null;
}

function login() {
  const homeRes = http.get(`${BASE_URL}/`);
  const csrfToken = getCsrfFromHome(homeRes);
  if (!csrfToken) return false;

  const loginRes = http.post(
    `${BASE_URL}/`,
    {
      csrfmiddlewaretoken: csrfToken,
      action: "login",
      email: TEST_EMAIL,
      password: TEST_PASSWORD,
    },
    {
      headers: {
        "Content-Type": "application/x-www-form-urlencoded",
        Referer: `${BASE_URL}/`,
      },
      redirects: 0,
    }
  );
  return loginRes.status === 302 || loginRes.status === 303;
}

export default function () {
  if (!TEST_EMAIL || !TEST_PASSWORD) {
    throw new Error("Set TEST_EMAIL and TEST_PASSWORD env vars");
  }

  const ok = login();
  check(ok, { "login ok": (v) => v === true });
  if (!ok) return;

  const dash = http.get(`${BASE_URL}/app/`);
  check(dash, { "GET /app/ 200": (r) => r.status === 200 });

  const course = http.get(`${BASE_URL}/app/courses/${COURSE_SLUG}/`);
  check(course, { "GET course 200/302": (r) => [200, 302].includes(r.status) });

  const search = http.get(`${BASE_URL}/api/search/lessons/?q=${encodeURIComponent(SEARCH_Q)}`);
  check(search, { "GET search api 200/403": (r) => [200, 403].includes(r.status) });

  const profile = http.get(`${BASE_URL}/api/profile/`);
  check(profile, { "GET profile api 200": (r) => r.status === 200 });

  sleep(1 + Math.random());
}
