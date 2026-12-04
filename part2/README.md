# Lab Queue Service (Part 2)

A lightweight Python HTTP service for managing a lab queue, stored on a Docker named volume with file-level locking (`fcntl.flock`) and atomic file replacement (`os.replace`).

## Running Tests (Without Docker)

```bash
cd part2
python -m pip install -r requirements-dev.txt
pytest
```

## Running with Docker Compose (3 Replicas + Nginx Reverse Proxy)

1. Copy `.env.example` to `.env`:
   ```bash
   cp .env.example .env
   ```
2. Start 3 `app` replicas behind the Nginx reverse proxy:
   ```bash
   docker compose up -d --build --scale app=3
   docker compose restart proxy
   docker compose ps
   ```
3. Run concurrency tests (on an empty queue):
   ```bash
   python tools/concurrent_join.py --url http://localhost:8000 --drain
   python tools/concurrent_next.py --url http://localhost:8000
   ```

## Running Bonus Version (Redis Backend + Prometheus Monitoring)

```bash
cd part2/bonus
cp .env.example .env
docker compose -f compose.bonus.yaml up -d --build --scale app=3
docker compose -f compose.bonus.yaml restart proxy
```

- Queue API via Nginx: `http://localhost:8000`
- Prometheus UI: `http://localhost:9090`
