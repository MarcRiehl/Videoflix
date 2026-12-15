<p align="center">
  <img src="assets/logo/logo-videoflix.svg" alt="Videoflix logo" width="320">
</p>

# Videoflix Backend

REST API for the video streaming platform Videoflix, built with Django and
Django REST Framework. Videos are uploaded in the admin panel, converted to
HLS in the background and streamed to logged-in users.

The whole backend runs in Docker. You do not need to install Python,
PostgreSQL, Redis or ffmpeg on your machine.

## Table of Contents

- [Features](#features)
- [Tech Stack](#tech-stack)
- [Prerequisites](#prerequisites)
- [Installation](#installation)
  - [1. Clone the repository](#1-clone-the-repository)
  - [2. Create the `.env` file](#2-create-the-env-file)
  - [3. Edit the `.env` file](#3-edit-the-env-file)
  - [4. Build and start the containers](#4-build-and-start-the-containers)
  - [5. Check the installation](#5-check-the-installation)
- [Environment Variables](#environment-variables)
- [Usage](#usage)
- [API Endpoints](#api-endpoints)
  - [Authentication](#authentication)
  - [Videos](#videos)
- [Useful Commands](#useful-commands)
- [Troubleshooting](#troubleshooting)
- [License](#license)

## Features

- Registration with account activation by email
- Login with JWT in HTTP-only cookies, token refresh and logout
- Password reset by email
- Video upload in the Django admin panel
- Automatic conversion to HLS in 480p, 720p and 1080p, including a thumbnail
- Background processing with Django RQ: emails in the queue `default`,
  video conversion in the queue `low`, each with its own worker
- Cached video list (Redis)
- Video files are only available to logged-in users

## Tech Stack

| Area | Technology |
|---|---|
| Language / framework | Python 3.12, Django, Django REST Framework |
| Authentication | Simple JWT with HTTP-only cookies |
| Database | PostgreSQL |
| Cache and task queue | Redis, django-redis, Django RQ |
| Video conversion | ffmpeg |
| Web server | Gunicorn behind Nginx |
| Infrastructure | Docker, Docker Compose |

## Prerequisites

- [Docker](https://docs.docker.com/get-docker/) with Docker Compose
  (included in Docker Desktop)
- [Git](https://git-scm.com/)
- An SMTP account for sending emails
- The Videoflix frontend, served at `http://127.0.0.1:5500`
  (for example with the VS Code extension *Live Server*)

## Installation

### 1. Clone the repository

```bash
git clone https://github.com/MarcRiehl/Videoflix.git
cd Videoflix
```

### 2. Create the `.env` file

Linux, macOS or Git Bash:

```bash
cp .env.template .env
```

Windows PowerShell:

```powershell
Copy-Item .env.template .env
```

### 3. Edit the `.env` file

Open `.env` and set at least these values:

- `SECRET_KEY`
- `DJANGO_SUPERUSER_PASSWORD` and `DJANGO_SUPERUSER_EMAIL`
- `DB_NAME`, `DB_USER` and `DB_PASSWORD`
- all `EMAIL_*` variables and `DEFAULT_FROM_EMAIL`

You can generate a new secret key with:

```bash
docker run --rm python:3.12-alpine python -c "import secrets; print(secrets.token_urlsafe(50))"
```

> **Important:** The secret key and the admin password in `.env.template` are
> public. Always replace them and never commit your `.env` file.

See [Environment Variables](#environment-variables) for all settings.

### 4. Build and start the containers

Make sure Docker is running, then execute:

```bash
docker compose up --build -d
```

The first build takes a few minutes. On startup, the backend container
collects the static files, runs the database migrations, creates the admin
user and starts one task queue worker for emails and one for videos.

### 5. Check the installation

```bash
docker compose ps
```

These four containers should be running:

| Container | Purpose |
|---|---|
| `videoflix_web` | Nginx, available on port 8000 |
| `videoflix_backend` | Django, Gunicorn and the two RQ workers |
| `videoflix_database` | PostgreSQL |
| `videoflix_redis` | Redis |

Open the admin panel at <http://127.0.0.1:8000/admin/> and log in with
`DJANGO_SUPERUSER_EMAIL` and `DJANGO_SUPERUSER_PASSWORD`.

## Environment Variables

| Variable | Description |
|---|---|
| `DJANGO_SUPERUSER_USERNAME` | Username of the admin user created on startup |
| `DJANGO_SUPERUSER_PASSWORD` | Password of the admin user |
| `DJANGO_SUPERUSER_EMAIL` | Email address of the admin user |
| `SECRET_KEY` | Django secret key, required |
| `DEBUG` | `True` for local development, otherwise `False` |
| `ALLOWED_HOSTS` | Allowed host names, separated by commas |
| `CSRF_TRUSTED_ORIGINS` | Allowed frontend origins, separated by commas (also used for CORS) |
| `DB_NAME`, `DB_USER`, `DB_PASSWORD` | Name and credentials of the database |
| `DB_HOST`, `DB_PORT` | Database address, keep `db` and `5432` for Docker |
| `REDIS_HOST`, `REDIS_PORT`, `REDIS_DB` | Redis connection of the task queue |
| `REDIS_LOCATION` | Redis URL of the cache |
| `EMAIL_HOST`, `EMAIL_PORT` | Address and port of the SMTP server |
| `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD` | Credentials of the SMTP account |
| `EMAIL_USE_TLS`, `EMAIL_USE_SSL` | Encryption of the SMTP connection |
| `DEFAULT_FROM_EMAIL` | Sender address, must be a valid email address |

Only one of the two encryption settings may be `True`:

| Port | `EMAIL_USE_TLS` | `EMAIL_USE_SSL` |
|---|---|---|
| 587 | `True` | `False` |
| 465 | `False` | `True` |

After changing `.env`, recreate the backend container:

```bash
docker compose up -d --force-recreate backend
```

The database name and credentials are only applied when the database is
created for the first time.

With `DEBUG=False`, the login cookies are only sent over HTTPS.

## Usage

1. Open the admin panel and add a video with title, description, category
   and video file. The thumbnail is optional. If it is missing, it is created
   from the video.
2. The video is converted in the background. This can take several minutes,
   depending on its length. A conversion is stopped after 60 minutes.
3. When the conversion is finished, `is_converted` is set in the admin panel
   and the video appears in the frontend.
4. Open the frontend at `http://127.0.0.1:5500`, sign up, activate the account
   with the link in the email and log in.

Always open the frontend with `127.0.0.1` and not with `localhost`. Otherwise
the browser does not send the login cookies to the API.

## API Endpoints

Base URL: `http://127.0.0.1:8000/api/`

### Authentication

| Method | Endpoint | Request body | Description |
|---|---|---|---|
| POST | `register/` | `email`, `password`, `confirmed_password` | Create an inactive account and send the activation email |
| GET | `activate/<uidb64>/<token>/` | – | Activate the account |
| POST | `login/` | `email`, `password` | Log in and set the cookies |
| POST | `logout/` | – | Log out, delete the cookies and block the refresh token |
| POST | `token/refresh/` | – | Renew the access token with the refresh cookie |
| POST | `password_reset/` | `email` | Send the password reset email |
| POST | `password_confirm/<uidb64>/<token>/` | `new_password`, `confirm_password` | Set a new password |

Links in emails are valid for 20 hours.

### Videos

All video endpoints require a login.

| Method | Endpoint | Description |
|---|---|---|
| GET | `video/` | List of all converted videos, newest first |
| GET | `video/<movie_id>/<resolution>/index.m3u8` | HLS manifest |
| GET | `video/<movie_id>/<resolution>/<segment>/` | HLS video segment |

Available resolutions: `480p`, `720p` and `1080p`.

## Useful Commands

| Command | Purpose |
|---|---|
| `docker compose exec backend python manage.py test` | Run the tests |
| `docker compose logs -f backend` | Follow the backend logs |
| `docker compose restart backend` | Restart the backend and the workers |
| `docker compose up --build -d` | Rebuild, for example after changing `requirements.txt` |
| `docker compose down` | Stop and remove the containers, data is kept |
| `docker compose down -v` | Also **delete all data**, including users and videos |

## Troubleshooting

**A container does not start**
Check the logs with `docker compose logs backend`.

**Port 8000 is already in use**
Stop the other application, because the frontend expects the API on port 8000.

**No email arrives or the registration fails**
Check the `EMAIL_*` variables and the spam folder. Emails are sent by the
worker of the queue `default` and retried three times after 10, 30 and
60 seconds. SMTP errors are shown in the backend logs.

**A video does not appear in the frontend**
Check in the admin panel whether `is_converted` is set. If it is not set, the
conversion is still running or has failed. Details are shown in the backend
logs.

## License

This project was created exclusively as part of the Developer Akademie training program. It is intended for educational and demonstration purposes only and is not licensed for free use, distribution, modification, or redistribution without prior permission from the author.
