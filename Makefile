.PHONY: up down test seed shell lint format

up:
	docker compose up --build

down:
	docker compose down -v

test:
	docker compose run --rm web pytest

seed:
	docker compose run --rm web python manage.py seed_benchmark

benchmark:
	docker compose run --rm web python manage.py run_benchmark --fresh

design-pdf:
	docker compose run --rm web python docs/export_design_pdf.py docs/DESIGN.pdf

shell:
	docker compose run --rm web python manage.py shell

makemigrations:
	docker compose run --rm web python manage.py makemigrations

migrate:
	docker compose run --rm web python manage.py migrate

collectstatic:
	docker compose run --rm web python manage.py collectstatic --noinput

lint:
	docker compose run --rm web ruff check .

format:
	docker compose run --rm web ruff check --fix . && docker compose run --rm web black . && docker compose run --rm web isort .

createsuperuser:
	docker compose run --rm web python manage.py createsuperuser