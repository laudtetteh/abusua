import json
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class WebComposeBaselineTests(unittest.TestCase):
    def test_web_manifest_has_build_and_start_scripts_without_provider_packages(self):
        manifest = json.loads((ROOT / "web" / "package.json").read_text())

        self.assertEqual(manifest["scripts"]["build"], "next build")
        self.assertEqual(manifest["scripts"]["start"], "next start")
        self.assertIn("next", manifest["dependencies"])
        self.assertNotIn("firebase", manifest["dependencies"])
        self.assertNotIn("@supabase", json.dumps(manifest))

    def test_page_uses_server_side_synthetic_session_and_graceful_failure(self):
        page = (ROOT / "web" / "app" / "page.tsx").read_text()

        self.assertIn("process.env.API_BASE_URL", page)
        self.assertIn("process.env.SYNTHETIC_SESSION_TOKEN", page)
        self.assertIn('Authorization: `Bearer ${SYNTHETIC_SESSION_TOKEN}`', page)
        self.assertIn('Status: {signedIn ? "signed-in" : "API unavailable"}', page)
        self.assertIn("The API session boundary is unavailable", page)
        self.assertIn('cache: "no-store"', page)
        self.assertIn("AbortSignal.timeout(WEB_API_TIMEOUT_MS)", page)

    def test_compose_defines_healthy_three_service_path(self):
        compose = (ROOT / "docker-compose.yml").read_text()

        for service in ("db:", "api:", "web:"):
            self.assertIn(f"\n  {service}", compose)
        self.assertIn('127.0.0.1:${WEB_HOST_PORT:-53000}:3000', compose)
        self.assertIn('127.0.0.1:${API_HOST_PORT:-58000}:8000', compose)
        self.assertIn("API_BASE_URL: http://api:8000", compose)
        self.assertIn("SYNTHETIC_SESSION_TOKEN: synthetic-session-methodist", compose)
        self.assertIn("condition: service_healthy", compose)
        self.assertIn("http://127.0.0.1:8000/health", compose)
        self.assertIn("http://127.0.0.1:3000/", compose)

    def test_web_image_contains_required_layout_and_production_command(self):
        dockerfile = (ROOT / "web" / "Dockerfile").read_text()

        self.assertIn("FROM node:20-alpine", dockerfile)
        self.assertIn("COPY web/app/page.tsx /app/app/page.tsx", dockerfile)
        self.assertIn("> /app/app/layout.tsx", dockerfile)
        self.assertIn('CMD ["npm", "run", "start"]', dockerfile)
        self.assertNotIn("--no-verify", dockerfile)

    def test_web_smoke_proves_session_and_api_failure_fallback(self):
        smoke = (ROOT / "staging" / "web_smoke.sh").read_text()

        self.assertIn("up -d --build --wait db api web", smoke)
        self.assertIn("COMPOSE_PROJECT_NAME", smoke)
        self.assertIn("--remove-orphans", smoke)
        self.assertIn("next_port", smoke)
        self.assertIn('api_port="$(next_port)"', smoke)
        self.assertIn('web_port="$(next_port)"', smoke)
        self.assertIn("export API_HOST_PORT WEB_HOST_PORT", smoke)
        self.assertIn("start_stack()", smoke)
        self.assertIn("for attempt in 1 2 3", smoke)
        self.assertIn("address already in use", smoke)
        self.assertIn("Unable to reserve isolated API and web ports", smoke)
        self.assertIn('[[ "${BASH_SOURCE[0]}" == "$0" ]]', smoke)
        self.assertIn("signed-in", smoke)
        self.assertIn("t_methodist", smoke)
        self.assertIn("stop api", smoke)
        self.assertIn("API unavailable", smoke)

    def test_web_timeout_smoke_uses_hanging_synthetic_api(self):
        smoke = (ROOT / "staging" / "web_timeout_smoke.sh").read_text()
        makefile = (ROOT / "Makefile").read_text()

        self.assertIn("web-timeout-smoke:", makefile)
        self.assertIn("docker network create", smoke)
        self.assertIn("docker network rm", smoke)
        self.assertIn("docker image rm", smoke)
        self.assertIn("s.accept()", smoke)
        self.assertLess(smoke.index('api_image="${COMPOSE_PROJECT_NAME}-api"'), smoke.index('build api web'))
        self.assertIn("for _ in {1..40}", smoke)
        self.assertIn("AbortSignal", (ROOT / "web" / "app" / "page.tsx").read_text())
        self.assertIn("PASS web hung API timeout fallback", smoke)


if __name__ == "__main__":
    unittest.main()
