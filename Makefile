.PHONY: test eval

test:
	python3 -m unittest discover -s tests -v

eval:
	python3 -m evals.run_evals
