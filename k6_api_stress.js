import http from "k6/http";
import { check, sleep } from "k6";
import { parseHTML } from "k6/html";

const BASE_URL = __ENV.BASE_URL || "http://127.0.0.1:8000";
const TEST_EMAIL = __ENV.TEST_EMAIL || "";
const TEST_PASSWORD = __ENV.TEST_PASSWORD || "";
const COURSE_ID = __ENV.COURSE_ID || "";
const SEARCH_Q = __ENV.SEARCH_Q || "sql";

export const options = {
  stages: [
    { duration: "20s", target: 10 },
    { duration: "1m", target: 25 },
    { duration: "20s", target: 0 },
  ],
  thresholds: {
    http_req_failed: ["rate<0.08"],
    http_req_duration: ["p(95)<2000"],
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
  if (!ok) return;

  const r1 = http.get(`${BASE_URL}/api/search/lessons/?q=${encodeURIComponent(SEARCH_Q)}`);
  check(r1, { "search api 200/403": (r) => [200, 403].includes(r.status) });

  const r2 = http.get(`${BASE_URL}/api/profile/`);
  check(r2, { "profile api 200": (r) => r.status === 200 });

  const r3 = http.get(`${BASE_URL}/api/notes/`);
  check(r3, { "notes api 200": (r) => r.status === 200 });

  if (COURSE_ID) {
    const r4 = http.get(`${BASE_URL}/api/group-chat/?course_id=${COURSE_ID}`);
    check(r4, { "group chat api 200/403": (r) => [200, 403].includes(r.status) });
  }

  sleep(0.5 + Math.random());
}
