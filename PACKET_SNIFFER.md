# Win10 命令行抓包工具

`packet_sniffer.c` 使用 Npcap 的 libpcap 兼容 API 抓包，显示时间、原始长度、源/目标地址、端口、协议及 TCP/UDP/ICMP 信息。支持 Ethernet、常见 VLAN、环回和原始 IP 链路，以及 IPv4、IPv6 扩展头、ARP、TCP、UDP 和 ICMP。

## 运行条件

- 64 位 Windows 10。
- 安装 [Npcap](https://npcap.com/#download)。默认安装模式与 WinPcap API 兼容模式均可。
- 建议以管理员身份运行终端。仅在有权抓包的网络上使用。
- Npcap 是运行依赖；程序会动态加载它，不需要把 DLL 或 SDK 放进项目目录。

## 使用

直接运行，列出网卡后按提示选择：

```bat
win10-packet-sniffer.exe
```

也可传入接口编号和可选 BPF 过滤器：

```bat
win10-packet-sniffer.exe 1
win10-packet-sniffer.exe 1 "tcp port 443"
win10-packet-sniffer.exe 1 "host 192.168.1.10 and (tcp or udp)"
win10-packet-sniffer.exe 1 "arp or icmp"
```

按 `Ctrl+C` 停止。`--help` 显示命令行帮助，此操作不需要安装 Npcap。

## 本地编译

在“x64 Native Tools Command Prompt for VS”中执行：

```bat
cl /nologo /std:c11 /W4 /WX /O2 /utf-8 packet_sniffer.c /Fe:win10-packet-sniffer.exe /link ws2_32.lib
```

只需要 Visual Studio 的 MSVC 生成工具，不需要 Npcap SDK。

## GitHub Actions

工作流 `.github/workflows/build-windows-sniffer.yml` 在相关源码变更或手动触发时运行：

1. 使用 `windows-latest` 和 MSVC 编译 64 位 EXE，所有编译警告视为错误。
2. 在 Windows 运行 `--help` 冒烟测试。
3. 将 `win10-packet-sniffer.exe` 上传为 `win10-packet-sniffer-x64` Artifact，保留 30 天。

有仓库权限的用户也可下载指定运行的产物：

```bash
gh run download <run-id> --repo snoopies/3d --name win10-packet-sniffer-x64
```
