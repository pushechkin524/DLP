import http from "k6/http";
import { check, sleep } from "k6";

const BASE_URL = __ENV.BASE_URL || "http://127.0.0.1:8000";
const COURSE_SLUG = __ENV.COURSE_SLUG || "python";

export const options = {
  stages: [
    { duration: "15s", target: 5 },
    { duration: "30s", target: 15 },
    { duration: "15s", target: 0 },
  ],
  thresholds: {
    http_req_failed: ["rate<0.03"],
    http_req_duration: ["p(95)<1200"],
  },
};

export default function () {
  const r1 = http.get(`${BASE_URL}/`);
  check(r1, { "GET / 200": (r) => r.status === 200 });

  const r2 = http.get(`${BASE_URL}/courses/${COURSE_SLUG}/about/`);
  check(r2, { "GET sale page 200/302": (r) => [200, 302].includes(r.status) });

  const r3 = http.get(`${BASE_URL}/api/schema/`);
  check(r3, { "GET api/schema 200": (r) => r.status === 200 });

  sleep(1);
}
