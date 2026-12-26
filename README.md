# March of Empires Proxy

> 面向 Steam 版《March of Empires》的专用代理工具：TUN 模式接管游戏流量，自动抓取节点 → 测速筛选 → 写入配置，只让游戏走代理，其他应用保持原网络走向。

[English](#english) | 中文

---

## 功能特性

- **游戏专用分流**：TUN 模式 + 进程名 / 域名 / IP 规则，仅 `MOE.exe`、`MOE-Win64-Shipping.exe` 及 Gameloft 相关流量走代理，其余应用直连。
- **防绕过**：`strict-route` 严格路由、DNS 劫持（UDP/TCP 53）、`find-process-mode: always`，游戏进程的任意连接都被识别并指向代理组。
- **节点自动维护**：每天检查现有节点可用性（基准：gstatic + Gameloft 联邦网关，≤500ms）；不足数量时自动抓取公开订阅源补充，测速达标后写入；节点上限 30 个。
- **仅保留 UDP 节点**：只收录可转发 UDP 的协议（ss / vmess / vless / trojan / hysteria2 / anytls / tuic / socks5）；HTTP CONNECT 类型仅支持 TCP，会被自动剔除。
- **手动 / 自动切换**：双击列表节点手动切换；可勾选“自动切换最优节点”，当前节点超时或超过 500ms 时自动换下一个可用节点。
- **退出即还原**：不运行时不修改系统网络设置，关闭后主流量恢复原走向。

## 工作原理

1. 内核为 [mihomo (Clash.Meta)](https://github.com/MetaCubeX/mihomo)，以 TUN 虚拟网卡接管流量。
2. 规则按顺序匹配：游戏进程名 → Gameloft 域名 → 游戏服端口 / IP 网段 → 兜底直连。
3. 命中规则的连接进入 `PROXY` 代理组，由当前选中节点转发；未命中的应用保持直连。

## 环境依赖

- Windows 10 / 11
- Python 3.10 或更高版本（加入 PATH）
- mihomo 内核：将编译好的内核命名为 `verge-mihomo.exe`，放到 `core/` 目录
- GeoIP 库：`Country.mmdb` 放到 `core/` 目录（用于节点国家标识）

> 仓库不附带内核二进制与地理库，请从上述官方渠道自行获取后放入 `core/`。

## 目录结构

```
march-of-empires-proxy/
├─ 启动.bat              # 启动软件（自动申请管理员权限，TUN 需要）
├─ 更新节点.bat          # 手动执行一次节点抓取 + 测速 + 写入
├─ app.py                # 图形界面（tkinter + 托盘图标）
├─ core.py                # 节点抓取、测速、筛选、写入
├─ proxy_manager.py       # mihomo 运行时配置、启停、节点切换、分流规则
├─ updater.py            # 命令行更新器（供计划任务调用）
├─ nodes.example.yaml    # 节点配置示例（复制为 nodes.yaml 使用）
├─ nodes.yaml            # 当前节点（本地生成，不入库）
├─ state.json            # 本地状态（不入库）
├─ runtime/               # 运行时配置与日志（不入库）
└─ core/
   ├─ verge-mihomo.exe   # mihomo 内核（自行放置）
   └─ Country.mmdb       # GeoIP 国家库（自行放置）
```

## 使用方法

1. 安装 Python 3.10+，把内核 `verge-mihomo.exe` 和 `Country.mmdb` 放入 `core/`。
2. 双击 `启动.bat`，弹出 UAC 时点“是”。
3. 界面点击 **启动代理**，状态变为“运行中”后再启动游戏，游戏流量即走当前节点。
4. 换节点：列表中双击目标节点，或勾选“自动切换最优节点”。
5. 点击 **测速更新节点** 可立即检查并补充节点；软件首次启动会自动检查一次，也可用计划任务定时运行 `updater.py --update`。

## 命令行

```bash
python updater.py --update   # 抓取节点、测速并写入 nodes.yaml
python updater.py --status   # 查看上次更新状态与当前节点
```

## 常见问题

- **提示需要管理员权限**：TUN 网卡创建需要管理员，`启动.bat` 会自动提权。
- **与 Clash Verge 等 TUN 工具冲突**：请先退出对方软件或关闭其 TUN 模式，避免路由冲突。
- **个别节点超时**：免费节点存在波动，双击切换到其他节点即可。
- **日志位置**：`runtime/app.log`、`runtime/mihomo.log`。

## 免责声明

本项目仅用于**学习与技术交流**。使用者须自行遵守所在国家 / 地区的法律法规，因使用本软件产生的一切责任由使用者本人承担，与作者无关。软件内节点均来自公开第三方订阅源，作者不对节点的可用性、稳定性或合法性作任何保证。请勿将本项目用于任何违反法律法规或服务条款的用途。

---

## English

<a id="english"></a>

# March of Empires Proxy

A dedicated proxy helper for the Steam version of *March of Empires*. It uses a TUN virtual NIC to capture game traffic, automatically fetches nodes, filters them by latency, and writes the working config. Only the game goes through the proxy; all other apps keep their original network path.

## Features

- **Game-only routing**: TUN mode with process-name / domain / IP rules. Only `MOE.exe`, `MOE-Win64-Shipping.exe`, and Gameloft traffic are proxied; everything else connects directly.
- **Anti-bypass**: strict-route, DNS hijacking (UDP/TCP 53), and `find-process-mode: always` so every connection from the game process is matched and sent to the proxy group.
- **Auto node maintenance**: checks existing nodes against gstatic and the Gameloft federation gateway (≤500 ms); fetches public subscriptions when short of the target count, keeps only nodes that pass the latency test (max 30).
- **UDP-only nodes**: only UDP-capable protocols are kept (ss / vmess / vless / trojan / hysteria2 / anytls / tuic / socks5). HTTP CONNECT nodes are TCP-only and are excluded automatically.
- **Manual / auto switch**: double-click a node to switch; enable auto-switch to fall back to another healthy node when the current one times out or exceeds 500 ms.
- **Clean exit**: when not running, no system network setting is changed.

## How it works

1. The [mihomo (Clash.Meta)](https://github.com/MetaCubeX/mihomo) core runs with a TUN virtual NIC.
2. Rules match in order: game process name → Gameloft domain → game port / IP subnet → direct fallback.
3. Matched connections go to the `PROXY` group and are forwarded by the selected node; unmatched apps stay direct.

## Requirements

- Windows 10 / 11
- Python 3.10+ (on PATH)
- mihomo core: place the compiled binary as `core/verge-mihomo.exe`
- GeoIP database: place `Country.mmdb` in `core/`

> The repository does not bundle the core binary or GeoIP database; download them from the official sources above and drop them into `core/`.

## Usage

1. Install Python 3.10+, place `verge-mihomo.exe` and `Country.mmdb` in `core/`.
2. Run `启动.bat` (allow the UAC prompt; admin rights are required for the TUN NIC).
3. Click **Start Proxy** in the UI, then launch the game. Game traffic goes through the selected node.
4. Double-click a node to switch, or enable auto-switch.
5. Click **Test & Update Nodes** to refresh manually; the app also checks on first start, or schedule `updater.py --update`.

## CLI

```bash
python updater.py --update   # fetch nodes, test latency, write nodes.yaml
python updater.py --status   # show last update and current node
```

## Disclaimer

This project is for **learning and technical exchange only**. You must comply with the laws and regulations of your country or region. You are solely responsible for any consequence of using this software. Nodes are sourced from public third-party subscriptions; the author makes no guarantee about their availability, stability, or legality. Do not use this project for any unlawful purpose.

---

## ☕ 支持作者 / Buy me a coffee

如果这个工具帮到了你，欢迎扫码打赏，你的支持会让我继续维护下去。

If this tool helps you, feel free to buy me a coffee — your support keeps this project going.

<div align="center">

| 微信 WeChat | 支付宝 Alipay |
| :---: | :---: |
| ![WeChat](https://api.qrserver.com/v1/create-qr-code/?size=220x220&data=https%3A%2F%2Fpayapp.wechatpay.cn%2Fsjt%2Fqr%2FAQFNflwq4sQdvA0_WXfvyoPP%3Fq%3Dapp) | ![Alipay](https://api.qrserver.com/v1/create-qr-code/?size=220x220&data=https%3A%2F%2Fqr.alipay.com%2Ffkx11513qb5ivymml4duz56%3Ft%3D1749976236861) |

</div>
