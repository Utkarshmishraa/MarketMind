# Athena Deployment & Operations Guide

## Table of Contents
1. [Local Development Setup](#local-development-setup)
2. [Docker Deployment](#docker-deployment)
3. [Production Deployment](#production-deployment)
4. [Monitoring & Observability](#monitoring--observability)
5. [Troubleshooting](#troubleshooting)
6. [Performance Tuning](#performance-tuning)

---

## Local Development Setup

### Prerequisites
- Python 3.12+
- Node.js 20+
- Ollama (for local LLM)
- Docker & Docker Compose (optional, for containerized dev)

### Setup Steps

```bash
# 1. Clone and navigate to project
cd athena-clean

# 2. Set up Python environment
cd app/ai
python -m venv .venv
source .venv/bin/activate  # or .\.venv\Scripts\activate on Windows
pip install -r requirements.txt

# 3. Set up Node environment
cd ../client
npm install

# 4. Configure environment
cp ../../.env.example ../../.env.local
# Edit .env.local with your API keys and paths

# 5. Start Ollama (in another terminal)
ollama serve

# 6. Pull a model (one-time)
ollama pull llama3.1:8b

# 7. Run AI engine
cd ../ai
source .venv/bin/activate
python main.py

# 8. Run client (in another terminal)
cd app/client
npm run dev
```

Visit http://localhost:3000

---

## Docker Deployment

### Quick Start

```bash
# 1. Copy environment template
cp .env.example .env

# 2. Edit .env with your configuration
nano .env

# 3. Build and start
docker-compose up -d

# 4. Check logs
docker-compose logs -f

# 5. Verify health
curl http://localhost:8000/health/ready
curl http://localhost:3000
```

### Individual Service Commands

```bash
# Build only AI engine
docker-compose build ai

# Build only client
docker-compose build client

# Start only AI engine
docker-compose up -d ai

# Restart a service
docker-compose restart ai

# Stop everything
docker-compose down

# Remove volumes (destructive)
docker-compose down -v
```

---

## Production Deployment

### Pre-Deployment Checklist
- [ ] All tests passing locally
- [ ] Environment variables configured correctly
- [ ] Secrets stored in secure vault (not in .env)
- [ ] SSL/TLS certificates obtained
- [ ] Database backups configured
- [ ] Monitoring alerts set up

### Kubernetes Deployment (Recommended)

```bash
# 1. Build and push images to registry
docker-compose build
docker tag athena-ai:latest your-registry/athena-ai:v1.0
docker tag athena-client:latest your-registry/athena-client:v1.0
docker push your-registry/athena-ai:v1.0
docker push your-registry/athena-client:v1.0

# 2. Apply Kubernetes manifests (see docs/k8s/)
kubectl apply -f docs/k8s/namespace.yml
kubectl apply -f docs/k8s/configmap.yml
kubectl apply -f docs/k8s/secrets.yml
kubectl apply -f docs/k8s/ai-deployment.yml
kubectl apply -f docs/k8s/client-deployment.yml
kubectl apply -f docs/k8s/services.yml
kubectl apply -f docs/k8s/ingress.yml

# 3. Verify deployments
kubectl get deployments -n athena
kubectl get pods -n athena
```

### Docker Swarm Deployment

```bash
# 1. Initialize swarm
docker swarm init

# 2. Deploy stack
docker stack deploy -c docker-compose.yml athena

# 3. Monitor
docker stack ps athena
docker service logs athena_ai
```

### VM/Bare Metal Deployment

```bash
# 1. SSH into server
ssh user@production-server

# 2. Clone repository
git clone https://github.com/your-org/athena.git
cd athena/athena-clean

# 3. Configure environment
sudo cp .env.production /etc/athena/.env
sudo chown athena:athena /etc/athena/.env
sudo chmod 600 /etc/athena/.env

# 4. Set up systemd services
sudo cp docs/systemd/athena-ai.service /etc/systemd/system/
sudo cp docs/systemd/athena-client.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable athena-ai athena-client
sudo systemctl start athena-ai athena-client

# 5. Verify
sudo systemctl status athena-ai athena-client
curl http://localhost:8000/health/ready
```

---

## Monitoring & Observability

### Health Endpoints

```bash
# Liveness probe (is service running?)
curl http://localhost:8000/health/live

# Readiness probe (is service ready for traffic?)
curl http://localhost:8000/health/ready

# Full metrics
curl http://localhost:8000/ai/metrics
```

### Log Access

```bash
# Docker logs
docker-compose logs -f ai
docker-compose logs -f client

# Kubernetes logs
kubectl logs -f deployment/athena-ai -n athena
kubectl logs -f deployment/athena-client -n athena

# Systemd logs
sudo journalctl -u athena-ai -f
sudo journalctl -u athena-client -f
```

### Performance Metrics

Monitor these key metrics:
- Request latency (p50, p95, p99)
- Error rate (4xx, 5xx)
- Throughput (requests/sec)
- Database query time
- RAG corpus size and search latency
- Memory usage
- CPU usage

---

## Troubleshooting

### Common Issues

#### "database is locked"
```bash
# Stop services, clear database locks
docker-compose down
docker volume rm athena_athena-data
docker-compose up -d
```

#### High memory usage
```bash
# Check memory limits in docker-compose.yml
# Adjust or restart services
docker-compose restart ai
```

#### Ollama model not loading
```bash
# Pull model explicitly
docker exec athena-ollama ollama pull llama3.1:8b

# Check available models
docker exec athena-ollama ollama list
```

#### Cannot connect to AI engine from client
```bash
# Verify network connectivity
docker-compose exec client curl http://ai:8000/health/live

# Check NEXT_PUBLIC_AI_BASE_URL in .env
docker-compose exec client env | grep NEXT_PUBLIC_AI_BASE_URL
```

### Debug Mode

```bash
# Enable debug logging
LOG_LEVEL=debug docker-compose up -d ai

# View detailed logs
docker-compose logs -f ai --tail=100
```

---

## Performance Tuning

### Database Optimization
```sql
-- Analyze and vacuum database
PRAGMA optimize;
VACUUM;
```

### LLM Performance
```bash
# Increase GPU layers for faster inference
LLM_GPU_LAYERS=40 docker-compose restart ai

# Increase thread count for better concurrency
LLM_THREADS=16 docker-compose restart ai
```

### News Fetching
```bash
# Increase concurrent workers
FEED_FETCH_WORKERS=12 docker-compose restart ai

# Adjust fetch interval (minutes)
FETCH_INTERVAL_MINUTES=10 docker-compose restart ai
```

### Caching
```bash
# Increase query cache TTL (seconds)
RAG_QUERY_CACHE_TTL_SECONDS=1800 docker-compose restart ai

# Adjust chunk size for better retrieval
RAG_CHUNK_SIZE=1024 docker-compose restart ai
```

---

## Backup & Recovery

### Backup Data Volumes
```bash
# Backup athena-data volume
docker run --rm \
  -v athena_athena-data:/data \
  -v $(pwd):/backup \
  alpine tar czf /backup/athena-data-backup.tar.gz -C / data

# Backup database
docker exec athena-ai sqlite3 /data/news.db ".backup '/data/backup.db'"
```

### Restore from Backup
```bash
# Restore data volume
docker run --rm \
  -v athena_athena-data:/data \
  -v $(pwd):/backup \
  alpine tar xzf /backup/athena-data-backup.tar.gz -C /

# Restore database
docker exec athena-ai sqlite3 /data/news.db ".restore '/data/backup.db'"
```

---

## Security Best Practices

1. **Use secrets management**: Never commit `.env` with real keys
2. **Enable HTTPS**: Use Nginx reverse proxy with SSL certificates
3. **Rate limiting**: Enable in `.env` (RATE_LIMIT_ENABLED=1)
4. **CORS hardening**: Restrict origins to trusted domains
5. **Regular updates**: Keep base images and dependencies current
6. **Network isolation**: Run services on internal network only
7. **Input validation**: All user inputs validated server-side
8. **Audit logging**: Monitor access and changes

---

## Scaling Recommendations

- **Horizontal Scaling**: Deploy multiple AI engine instances behind load balancer
- **Database**: Move from SQLite to PostgreSQL for concurrent writes
- **Caching**: Add Redis for query cache and session storage
- **Message Queue**: Add RabbitMQ for async news fetching
- **CDN**: Serve static assets from CDN
- **Monitoring**: Implement Prometheus + Grafana for metrics

