# PLACEHOLDER: keeps `docker compose up --build` working until Task 3 of #1
# (Build Offline FastAPI Customer Support AI + MCP Demo App) lands.
# Task 3 replaces this file with the real FastAPI image that runs demo/demo/server.py.
#
# For now it only serves a static page on port 8000 using Python's standard
# library, so it installs nothing and stays far below the 256m mem_limit.
FROM python:3.11-slim

WORKDIR /srv
RUN echo "demo-app placeholder: the FastAPI server arrives in Task 3 of issue #1" > index.html

EXPOSE 8000
CMD ["python", "-m", "http.server", "8000"]
