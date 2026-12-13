# ESP-Music QQ 音乐服务

为 ESP32-S3 音乐终端提供 QQ 音乐音源、服务器播放、本地缓存和下载能力。

当前生产部署是 OpenStick 裸机环境：

- 地址：`192.168.0.116`
- 代码：`/opt/qqmusic`
- Python：`/opt/qqmusic/venv`
- 数据：`/opt/qqmusic/data`
- 曲库：`/mnt/usb/music`

仓库里的 `Dockerfile`、`docker-compose.yml` 只保留为上游模板，线上没有使用 Docker。

## 系统关系

```text
QQ 音乐上游
    │
    ▼
qqmusic :3210
├── /v1/*             ESP 契约层
├── player.py         mpv 服务器播放器
├── download.py       USB/eMMC 缓存与下载
└── bt.py             蓝牙扫描/连接

qqweb :3211
├── /                网页播放器
└── /rest/*          Subsonic/OpenSubsonic 垫片

Navidrome :4533
└── /mnt/usb/music   本地曲库
```

## 主要能力

### QQ 音乐契约层

- 搜索、收藏、歌曲详情和播放直链
- QQ 模式：收藏、每日30首、百万收藏、新歌推荐、刷歌、雷达
- 手机 QQ 音乐 App 扫码登录
- 登录凭据续期和失效检测
- 收藏 mid 快照，10 分钟后台刷新
- 收藏增删写回 QQ，并回读收藏数校验

### 服务器播放器

- 单 mpv 进程，支持 USB DAC 和蓝牙音箱
- ESP 通过 `/v1/player/*` 控制并镜像状态
- USB DAC 拔插后记录位置并恢复
- 蓝牙暂停时 suspend A2DP sink，恢复前再唤醒
- 播放中切设备按歌曲 id 恢复，避免换成另一首

### 蓝牙本地缓存优先

仅服务器蓝牙模式的 QQ 歌曲启用：

1. 命中本地缓存则直接播放
2. 未命中先停止旧歌并 suspend 蓝牙 sink
3. 完整下载 FLAC
4. 并行获取封面和歌词
5. ffmpeg 内嵌封面并写标签
6. 安装到 USB/eMMC
7. 唤醒 sink，mpv 播放本地绝对路径

准备期间不预取下一首，避免 Wi-Fi 与蓝牙争抢 2.4GHz。

缓存位置：

| 目录 | 上限 | 说明 |
|---|---:|---|
| `/mnt/usb/music/QQ下载` | 无 3GiB 限制 | 收藏和永久下载 |
| `/mnt/usb/music/QQ播放缓存` | 3GiB | LRU |
| `/opt/qqmusic/data/emmc_cache` | 128MiB | U 盘离线临时缓存 |

## 服务

| systemd 服务 | 端口 | 说明 |
|---|---:|---|
| `qqmusic.service` | 3210 | ESP 契约层、服务器播放器、下载缓存 |
| `qqweb.service` / `qqweb.socket` | 3211 | Subsonic 垫片和网页播放器 |
| `navidrome.service` | 4533 | 本地曲库 |
| `pulseaudio-system.service` | - | 蓝牙音频 |
| `qqmusic-nightly.timer` | - | 每天 03:00 维护 |

## 凌晨任务

`nightly_maintenance.py` 每天 03:00 执行：

1. 曲库盘离线超过等待时间则跳过
2. 有人在播放或准备缓存则跳过
3. 补齐 QQ 收藏歌曲和歌词
4. 完整缓存当天每日30首
5. 触发 Navidrome 扫描并等待 `scanning=false`
6. 扫描完成后重建 Navidrome「收藏」歌单

说明：

- 不创建「每日30首」Navidrome 歌单
- 收藏歌单只在扫描完成后同步
- 收藏下载依赖 `qqmusic-install-dl` 写 exfat 曲库
- 歌词回填同样必须经过该 helper

报告：

- `data/nightly_report.json`
- `data/sync_report.json`
- `data/sync_noauth.json`
- `data/fav_playlist_report.json`

## 常用接口

```text
GET  /v1/health
GET  /v1/list?mode=fav|daily|...
GET  /v1/url?id=<mid>
GET  /v1/lyric?id=<mid>
POST /v1/favorite?id=<mid>&on=1|0
POST /v1/cache/prewarm_daily?limit=30

GET  /v1/player/status
GET  /v1/player/play
GET  /v1/player/pause
GET  /v1/player/resume
GET  /v1/player/repeat?mode=list
POST /v1/player/audio?target=dac|bt
GET  /v1/player/output
POST /v1/player/output?target=dac|esp|bt
GET  /v1/player/sleep
POST /v1/player/sleep?min=5
GET  /v1/player/favorite
POST /v1/player/favorite?on=1|0

GET  /v1/download/add?id=<mid>
GET  /v1/download/list
GET  /v1/cache/status
POST /v1/cache/scan?wait=1&timeout=600

GET  /v1/bt/status
POST /v1/bt/scan
GET  /v1/bt/devices
POST /v1/bt/connect?addr=<mac>
```

完整接口见：

- https://github.com/spring-soft/lychee-music-hardware/blob/main/docs/api.md

## 配置与数据

`data/` 不进入 Git：

```text
data/
├── credential.json          QQ 登录态
├── player.json              播放器、Navidrome 账号和音量
├── web.json                 3211 登录账号
├── downloads.json           永久下载清单
├── playback_cache.json      播放缓存清单
├── cache_state.json         扫描状态
├── qq_favorite_mids.json    收藏 mid 快照
├── emmc_cache/
└── dl_stage/
```

不要提交或公开：

- `credential.json`
- `player.json`
- `web.json`
- ESP 的 `sdkconfig.local`

收藏歌单脚本从 `player.json` 的 `nav.user/password` 读取 Navidrome 账号，不再硬编码凭据。

## 部署

完整步骤见：

- [开发部署](deploy/README-deploy.md)
- https://github.com/spring-soft/lychee-music-hardware/blob/main/docs/development.md

常用验收：

```bash
curl -fsS 127.0.0.1:3210/v1/health
curl -fsS 127.0.0.1:3210/v1/player/status
curl -fsS 127.0.0.1:3210/v1/cache/status
systemctl is-active qqmusic qqweb navidrome
systemctl list-timers qqmusic-nightly.timer
```

服务启动约 8–12 秒，重启后不要用 `sleep 3` 判断失败。

## 安全边界

- `3210` 和 `3211` 没有为公网设计完整企业级鉴权。
- `3210` 不应暴露到公网。
- `3211` 有登录、限速和封禁保护，但仍只建议通过受控隧道访问。
- QQ 运行环境不能配置海外代理，否则上游接口会失败。

## 文档

- [当前架构](https://github.com/spring-soft/lychee-music-hardware/blob/main/docs/architecture.md)
- [开发与部署](https://github.com/spring-soft/lychee-music-hardware/blob/main/docs/development.md)
- [运行与运维](https://github.com/spring-soft/lychee-music-hardware/blob/main/docs/operations.md)
- [接口](https://github.com/spring-soft/lychee-music-hardware/blob/main/docs/api.md)
- [收藏与歌单同步](deploy/README-sync-favorites.md)
- [3211 Web 垫片](README-web.md)
