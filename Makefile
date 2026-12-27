.PHONY: test eval staging-smoke postgres-smoke api-smoke migrate

test:
	python3 -m unittest discover -s tests -v

eval:
	python3 -m evals.run_evals

staging-smoke:
	python3 -m staging.smoke

postgres-smoke:
	bash staging/postgres_smoke.sh

api-smoke:
	bash staging/api_smoke.sh

migrate:
	docker compose run --rm -e MIGRATION_DATABASE_URL=postgresql+psycopg://spike_admin:local-spike-only@db:5432/community_ops_spike api alembic upgrade head
