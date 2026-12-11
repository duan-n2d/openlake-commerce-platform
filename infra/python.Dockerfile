FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends curl gcc libpq-dev \
    && rm -rf /var/lib/apt/lists/*

COPY pyproject.toml ./
ARG PYTHON_EXTRAS=quality,transform,release-guard
RUN --mount=type=cache,target=/root/.cache/pip python -c \
    "import os, tomllib, subprocess, sys; p=tomllib.load(open('pyproject.toml','rb'))['project']; extras=os.environ['PYTHON_EXTRAS'].split(','); deps=p['dependencies']+[d for e in extras for d in p['optional-dependencies'][e]]; subprocess.check_call([sys.executable,'-m','pip','install',*deps])"

COPY . .
RUN --mount=type=cache,target=/root/.cache/pip pip install --no-deps -e .
