# Shortcuts. Run `make help` to list them.

help:
	@echo "make init       First-time setup: build, create migrations, start, load demo data"
	@echo "make up         Start everything"
	@echo "make down       Stop everything"
	@echo "make logs       Follow logs"
	@echo "make migrations Create migration files after changing models"
	@echo "make migrate    Apply migrations"
	@echo "make demo       Load demo branches, users, products and stock"
	@echo "make admin      Create an owner login for Django admin"

init:
	test -f .env || cp .env.example .env
	docker compose build
	docker compose up -d db redis
	$(MAKE) migrations
	docker compose up -d
	sleep 5
	$(MAKE) demo

up:
	docker compose up -d

down:
	docker compose down

logs:
	docker compose logs -f --tail=100

# Writes migration files into ./backend so they are kept in your code (commit them to git).
migrations:
	docker compose run --rm -e RUN_MIGRATIONS=0 -v ./backend:/app backend \
		python manage.py makemigrations core accounts catalog inventory transfers sales vendors online returns
	docker compose build backend celery celery-beat

migrate:
	docker compose exec backend python manage.py migrate

demo:
	docker compose exec backend python manage.py seed_demo

admin:
	docker compose exec backend python manage.py createsuperuser
