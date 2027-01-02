.PHONY: test eval staging-smoke postgres-smoke api-smoke migration-smoke web-smoke web-timeout-smoke migrate

test:
	python3 -m unittest discover -s tests -v

eval:
	python3 -m evals.run_evals

staging-smoke:
	python3 -m staging.smoke

postgres-smoke:
	bash staging/postgres_smoke.sh

migration-smoke:
	bash staging/migration_smoke.sh

api-smoke:
	bash staging/api_smoke.sh

web-smoke:
	bash staging/web_smoke.sh

web-timeout-smoke:
	bash staging/web_timeout_smoke.sh

migrate:
	docker compose --env-file .env run --rm migration alembic upgrade head
