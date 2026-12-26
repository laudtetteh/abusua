.PHONY: test eval staging-smoke

test:
	python3 -m unittest discover -s tests -v

eval:
	python3 -m evals.run_evals

staging-smoke:
	python3 -m staging.smoke
