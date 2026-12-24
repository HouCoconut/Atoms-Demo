# 单机部署说明（2 vCPU / 2 GiB 云服务器即可）

线上形态：**nginx（80/443，TLS 由 certbot 管理）** → 静态前端 `/opt/atoms/frontend/dist` + 反代 `/api` `/preview` `/health` 到 **uvicorn 127.0.0.1:8000**（systemd 常驻）；数据用本机 **PostgreSQL** 与 **Redis**。整个后端单进程（uvicorn 单 worker），因为 SSE 依赖进程内 asyncio 队列 + Redis Pub/Sub 广播，靠 Redis 实例心跳/run 归属保证重启可恢复（见 `docs/architecture-design.md`）。

无 Docker、不依赖服务器访问 GitHub：本地构建前端，打包后端源码 + `frontend/dist` 上传。

## 1. 系统准备

```bash
# 2 GiB 内存机器先加 2G swap（项目已有 Java 服务常驻时必需）
fallocate -l 2G /swapfile && chmod 600 /swapfile && mkswap /swapfile && swapon /swapfile
echo '/swapfile none swap sw 0 0' >> /etc/fstab

apt-get update
apt-get install -y postgresql redis-server python3-venv nginx
```

PostgreSQL 调小内存（`cd /tmp && sudo -u postgres psql` 里执行，逐条 `ALTER SYSTEM`）：`shared_buffers='32MB'`、`max_connections=20`、`work_mem='1MB'`、`maintenance_work_mem='32MB'`、`effective_cache_size='128MB'`、`max_worker_processes=2`、`max_parallel_workers=0`、`max_parallel_workers_per_gather=0`、`logging_collector=off`；然后 `systemctl restart postgresql`。

Redis（`/etc/redis/redis.conf`）：`maxmemory 32mb`、`maxmemory-policy noeviction`、`save ""`、`appendonly no`；然后 `systemctl restart redis-server`。

建库建用户：

```bash
useradd -m -d /opt/atoms atoms
sudo -u postgres psql -c "CREATE ROLE atoms LOGIN PASSWORD '<随机密码>';"
sudo -u postgres createdb -O atoms atoms_demo
```

## 2. 上传代码与依赖

本地：

```bash
cd frontend && npm ci && npm run build && cd ..
tar czf /tmp/atoms.tar.gz -C . backend/app backend/requirements.txt backend/.env.example frontend/dist
# 上传 /tmp/atoms.tar.gz 到服务器后解压：
#   mkdir -p /opt/atoms && tar xzf /tmp/atoms.tar.gz -C /opt/atoms
```

服务器：

```bash
python3 -m venv /opt/atoms/venv
/opt/atoms/venv/bin/pip install --no-cache-dir -i https://pypi.tuna.tsinghua.edu.cn/simple -r /opt/atoms/backend/requirements.txt
```

写 `/opt/atoms/backend/.env`（参考 `.env.example`）：`DEEPSEEK_API_KEY`、`POSTGRESQL_HOST=127.0.0.1/USER=atoms/PASSWORD=<同上>/DB=atoms_demo`、`REDIS_HOST=127.0.0.1`、`ALLOWED_ORIGINS=https://<域名>`。表在启动时自动建（`app/sql/schema.sql`）。

### 运行时验证依赖（headless Chromium）

`Verifier` 的第二层「后端运行验证」用 Playwright 驱动 headless Chromium 真实打开预览页。可选安装；未安装时该步骤自动降级为「跳过」，不影响静态校验与生成：

```bash
/opt/atoms/venv/bin/pip install -i https://pypi.tuna.tsinghua.edu.cn/simple playwright
PLAYWRIGHT_BROWSERS_PATH=/opt/ms-playwright /opt/atoms/venv/bin/playwright install chromium
# Debian bookworm 系：playwright install-deps 会按 Ubuntu 的 t64 包名找不到包，手动装这组即可
apt-get install -y libxkbcommon0 libgbm1 libnss3 libnspr4 libatk1.0-0 libatk-bridge2.0-0 libcups2 libdrm2 \
  libdbus-1-3 libxcomposite1 libxdamage1 libxfixes3 libxrandr2 libasound2 libpango-1.0-0 libcairo2 libglib2.0-0 \
  libx11-xcb1 libxcb-dri3-0 libxtst6
```

`deploy/atoms.service` 已设置 `Environment=PLAYWRIGHT_BROWSERS_PATH=/opt/ms-playwright`；`config.py` 另有一层目录兜底。

```bash
chmod 600 /opt/atoms/backend/.env
chown -R atoms:atoms /opt/atoms/backend /opt/atoms/venv
```

## 3. systemd 与 nginx

```bash
cp deploy/atoms.service /etc/systemd/system/atoms.service
systemctl daemon-reload && systemctl enable --now atoms
curl -s http://127.0.0.1:8000/health

cp deploy/nginx-atoms.conf /etc/nginx/conf.d/atoms.conf   # 改 server_name 为实际域名
nginx -t && systemctl reload nginx
certbot --nginx -d <域名> --non-interactive --agree-tos --redirect
```

## 4. 更新发布

```bash
# 本地重新 build 前端，打包上传解压覆盖 /opt/atoms（不动 .env 与 venv）
systemctl restart atoms        # SIGINT 优雅退出，重启后按实例心跳恢复中断的 run
```

## 5. 上线后检查

- `https://<域名>/health` → `status=ok`，`db.postgres=true`、`cache.redis=true`、`key_configured=true`
- 浏览器打开站点：新建对话 → 发一条「做一个 XX 落地页」→ 计划卡片 → 批准 → 生成 → 预览 iframe 正常渲染
- SSE 经 nginx 实时到达（`proxy_buffering off` 必须保留），生成过程中步骤状态实时刷新
