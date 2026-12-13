# 3211 Web / Subsonic 垫片

`qqweb` 是 QQ 音乐服务的第二个入口，和 ESP 使用的 `3210 /v1/*` 分开。

```text
qqmusic :3210
├── ESP 契约层
├── 服务器 mpv
└── 下载/缓存

qqweb :3211
├── /            浏览器网页播放器
├── /rest/*      Subsonic/OpenSubsonic
├── /login       Web 登录
├── /logout
├── /api/me
└── /healthz
```

## 文件

| 文件 | 作用 |
|---|---|
| `webapp.py` | 3211 FastAPI 入口、登录、安全响应头 |
| `subsonic_api.py` | Subsonic/OpenSubsonic 路由映射 |
| `websession.py` | HttpOnly cookie 会话 |
| `guard.py` | 登录失败封禁、限速、并发流保护 |
| `wwwweb/` | 网页播放器前端 |
| `deploy/qqweb.socket` | systemd socket activation |
| `deploy/qqweb.service` | 3211 服务 |
| `_rest_selftest.py` | Subsonic 协议自检 |

`data/web.json` 存放网页登录账号，权限应为 600，不进入 Git。

## 部署

```bash
install -o qqmusic -g qqmusic -m 644 webapp.py subsonic_api.py \
  websession.py guard.py /opt/qqmusic/
install -o qqmusic -g qqmusic -m 644 wwwweb/* /opt/qqmusic/wwwweb/
install -o root -g root -m 644 deploy/qqweb.socket /etc/systemd/system/
install -o root -g root -m 644 deploy/qqweb.service /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now qqweb.socket
systemctl restart qqweb
```

`data/web.json` 示例：

```json
{
  "user": "<Navidrome 用户>",
  "password": "<强密码>",
  "star_write": true
}
```

修改 `app.py` 的取数逻辑后，`qqmusic` 和 `qqweb` 都需要重启，因为垫片会复用 `app.py`。

## Subsonic 支持

基础：

- `ping`
- `getLicense`
- `getMusicFolders`
- `getUser`
- `getAvatar`
- `getScanStatus`

搜索和歌曲：

- `search3` / `search2` / `search`
- `getSong`
- `getRandomSongs`
- `getSimilarSongs2`
- `getTopSongs`
- `stream`
- `download`

歌单：

- `getPlaylists`
- `getPlaylist`
- `createPlaylist`
- `updatePlaylist`
- `deletePlaylist`

歌单写入会同步到 QQ 音乐；不是只保存在本地 JSON。

收藏：

- `getStarred`
- `getStarred2`
- `star`
- `unstar`

当前上游已支持取消收藏，写操作会回读收藏数校验。

专辑和歌手：

- `getAlbumList2`
- `getAlbum`
- `getArtists`
- `getArtist`
- `getArtistInfo2`

图片与歌词：

- `getCoverArt`
- `getLyricsBySongId`

其它：

- `scrobble`
- `getNowPlaying`
- `getPlayQueue`
- `savePlayQueue`
- `getOpenSubsonicExtensions`

未实现端点通常返回 `status=ok` 的空对象，让客户端降级而不是直接报错。

## 扫描

Navidrome 自动 Watcher 和周期扫描关闭。

下载/缓存任务完成后：

```bash
curl -X POST \
  '127.0.0.1:3210/v1/cache/scan?wait=1&timeout=600'
```

收藏歌单只在扫描完成后同步。

## 防护

`guard.py` 当前策略：

| 项 | 策略 |
|---|---|
| Web 登录失败 | 10 分钟 5 次后封 IP 15 分钟 |
| Subsonic 鉴权失败 | 5 分钟 20 次后封 IP 10 分钟 |
| 每 IP 请求 | 120 次/分钟，封面/头像除外 |
| 并发取流 | 全局最多 8 个 |
| 安全头 | CSP、X-Frame-Options、nosniff、Referrer-Policy |

内网、本机和 Tailscale 地址按受信来源处理，避免输错密码后把正常内网设备封掉。

查看：

```bash
curl -s http://127.0.0.1:3211/healthz
```

## 外网访问

推荐由 Cloudflare Tunnel 指向 `http://192.168.0.116:3211`。

不要把 `3210` 加进公网隧道：它是无鉴权的 ESP 控制面。

## 验证

```bash
curl -s http://127.0.0.1:3211/healthz
cd /opt/qqmusic
./venv/bin/python _rest_selftest.py
journalctl -u qqweb -n 100 --no-pager
```

## 已知限制

- 单账号。
- 不统计播放次数。
- 专辑列表主要提供新碟/最近/随机。
- QQ 直链通过 302 返回，客户端需要自行支持 Range。
- 整份收藏/歌单首次拉取可能需要翻多页，之后使用缓存。
- 进度条拖动是否可靠取决于客户端和 QQ 直链行为。
