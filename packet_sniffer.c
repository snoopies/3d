#define WIN32_LEAN_AND_MEAN
#define _WIN32_WINNT 0x0A00
#define _CRT_SECURE_NO_WARNINGS

#include <winsock2.h>
#include <ws2tcpip.h>
#include <windows.h>

#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

#define SNAP_LENGTH 65536
#define READ_TIMEOUT_MS 1000
#define PCAP_ERRBUF_SIZE 256
#define DLT_NULL 0
#define DLT_EN10MB 1
#define DLT_RAW 12
#define DLT_RAW_ALT 101

typedef unsigned int bpf_u_int32;
typedef struct pcap pcap_t;

typedef struct pcap_if {
    struct pcap_if *next;
    char *name;
    char *description;
    void *addresses;
    bpf_u_int32 flags;
} pcap_if_t;

struct pcap_pkthdr {
    struct timeval ts;
    bpf_u_int32 caplen;
    bpf_u_int32 len;
};

struct bpf_program {
    unsigned int bf_len;
    void *bf_insns;
};

typedef const char *(__cdecl *pcap_lib_version_fn)(void);
typedef int (__cdecl *pcap_findalldevs_fn)(pcap_if_t **, char *);
typedef void (__cdecl *pcap_freealldevs_fn)(pcap_if_t *);
typedef pcap_t *(__cdecl *pcap_open_live_fn)(const char *, int, int, int, char *);
typedef void (__cdecl *pcap_close_fn)(pcap_t *);
typedef const char *(__cdecl *pcap_geterr_fn)(pcap_t *);
typedef int (__cdecl *pcap_datalink_fn)(pcap_t *);
typedef int (__cdecl *pcap_compile_fn)(pcap_t *, struct bpf_program *, const char *, int, bpf_u_int32);
typedef int (__cdecl *pcap_setfilter_fn)(pcap_t *, struct bpf_program *);
typedef void (__cdecl *pcap_freecode_fn)(struct bpf_program *);
typedef int (__cdecl *pcap_next_ex_fn)(pcap_t *, struct pcap_pkthdr **, const unsigned char **);

typedef struct PcapAPI {
    HMODULE module;
    pcap_lib_version_fn pcap_lib_version;
    pcap_findalldevs_fn pcap_findalldevs;
    pcap_freealldevs_fn pcap_freealldevs;
    pcap_open_live_fn pcap_open_live;
    pcap_close_fn pcap_close;
    pcap_geterr_fn pcap_geterr;
    pcap_datalink_fn pcap_datalink;
    pcap_compile_fn pcap_compile;
    pcap_setfilter_fn pcap_setfilter;
    pcap_freecode_fn pcap_freecode;
    pcap_next_ex_fn pcap_next_ex;
} PcapAPI;

static volatile sig_atomic_t g_stop = 0;

static BOOL WINAPI console_handler(DWORD event)
{
    switch (event) {
    case CTRL_C_EVENT:
    case CTRL_BREAK_EVENT:
    case CTRL_CLOSE_EVENT:
    case CTRL_LOGOFF_EVENT:
    case CTRL_SHUTDOWN_EVENT:
        g_stop = 1;
        return TRUE;
    default:
        return FALSE;
    }
}

static void print_usage(const char *program)
{
    printf("Win10 Npcap 命令行抓包工具\n\n");
    printf("用法:\n");
    printf("  %s\n", program);
    printf("  %s <接口编号> [BPF过滤器]\n\n", program);
    printf("示例:\n");
    printf("  %s 1\n", program);
    printf("  %s 1 \"tcp port 443\"\n", program);
    printf("  %s 1 \"host 192.168.1.10 and (tcp or udp)\"\n\n", program);
    printf("不带参数运行会列出接口并提示选择。按 Ctrl+C 停止抓包。\n");
    printf("运行前需安装 Npcap: https://npcap.com/#download\n");
}

static int load_pcap(PcapAPI *api)
{
    wchar_t system_dir[MAX_PATH];
    wchar_t dll_path[MAX_PATH];
    UINT length;
    int result;

    memset(api, 0, sizeof(*api));
    length = GetSystemDirectoryW(system_dir, MAX_PATH);
    if (length == 0 || length >= MAX_PATH) {
        fprintf(stderr, "无法确定 Windows System32 目录。\n");
        return 0;
    }

    /* Npcap 默认安装在 System32\Npcap；兼容模式则安装到 System32。 */
    result = swprintf(dll_path, MAX_PATH, L"%ls\\Npcap\\wpcap.dll", system_dir);
    if (result < 0 || result >= MAX_PATH) {
        return 0;
    }
    api->module = LoadLibraryExW(
        dll_path, NULL, LOAD_LIBRARY_SEARCH_DLL_LOAD_DIR | LOAD_LIBRARY_SEARCH_SYSTEM32);

    if (api->module == NULL) {
        result = swprintf(dll_path, MAX_PATH, L"%ls\\wpcap.dll", system_dir);
        if (result < 0 || result >= MAX_PATH) {
            return 0;
        }
        api->module = LoadLibraryExW(
            dll_path, NULL, LOAD_LIBRARY_SEARCH_DLL_LOAD_DIR | LOAD_LIBRARY_SEARCH_SYSTEM32);
    }

    if (api->module == NULL) {
        fprintf(stderr,
                "无法加载 wpcap.dll。请安装 Npcap: https://npcap.com/#download\n");
        return 0;
    }

#define LOAD_PCAP_SYMBOL(name)                                                     \
    do {                                                                           \
        api->name = (name##_fn)GetProcAddress(api->module, #name);          \
        if (api->name == NULL) {                                                   \
            fprintf(stderr, "wpcap.dll 缺少函数: %s\n", #name);                  \
            FreeLibrary(api->module);                                               \
            api->module = NULL;                                                     \
            return 0;                                                              \
        }                                                                          \
    } while (0)

    LOAD_PCAP_SYMBOL(pcap_lib_version);
    LOAD_PCAP_SYMBOL(pcap_findalldevs);
    LOAD_PCAP_SYMBOL(pcap_freealldevs);
    LOAD_PCAP_SYMBOL(pcap_open_live);
    LOAD_PCAP_SYMBOL(pcap_close);
    LOAD_PCAP_SYMBOL(pcap_geterr);
    LOAD_PCAP_SYMBOL(pcap_datalink);
    LOAD_PCAP_SYMBOL(pcap_compile);
    LOAD_PCAP_SYMBOL(pcap_setfilter);
    LOAD_PCAP_SYMBOL(pcap_freecode);
    LOAD_PCAP_SYMBOL(pcap_next_ex);

#undef LOAD_PCAP_SYMBOL
    return 1;
}

static uint16_t read_be16(const unsigned char *data)
{
    return (uint16_t)(((uint16_t)data[0] << 8) | data[1]);
}

static void format_mac(const unsigned char *data, char *text, size_t size)
{
    snprintf(text, size, "%02x:%02x:%02x:%02x:%02x:%02x",
             data[0], data[1], data[2], data[3], data[4], data[5]);
}

static void format_ipv4(const unsigned char *data, char *text, size_t size)
{
    snprintf(text, size, "%u.%u.%u.%u", data[0], data[1], data[2], data[3]);
}

static void format_ipv6(const unsigned char *data, char *text, size_t size)
{
    if (InetNtopA(AF_INET6, data, text, (DWORD)size) == NULL) {
        snprintf(text, size, "<无效IPv6地址>");
    }
}

static void append_port(char *endpoint, size_t size, uint16_t port)
{
    size_t used = strlen(endpoint);
    if (used < size) {
        snprintf(endpoint + used, size - used, ":%u", (unsigned int)port);
    }
}

static const char *ip_protocol_name(unsigned int protocol)
{
    switch (protocol) {
    case 1: return "ICMP";
    case 2: return "IGMP";
    case 6: return "TCP";
    case 17: return "UDP";
    case 47: return "GRE";
    case 50: return "ESP";
    case 58: return "ICMPv6";
    case 89: return "OSPF";
    case 132: return "SCTP";
    default: return NULL;
    }
}

static void decode_transport(unsigned int ip_protocol,
                             const unsigned char *data,
                             size_t length,
                             char *source,
                             size_t source_size,
                             char *destination,
                             size_t destination_size,
                             char *protocol,
                             size_t protocol_size,
                             char *info,
                             size_t info_size)
{
    const char *name = ip_protocol_name(ip_protocol);
    uint16_t source_port;
    uint16_t destination_port;

    if (name != NULL) {
        snprintf(protocol, protocol_size, "%s", name);
    } else {
        snprintf(protocol, protocol_size, "IP-%u", ip_protocol);
    }

    if (ip_protocol == 6) {
        if (length < 20) {
            snprintf(info, info_size, "TCP 头被截断");
            return;
        }
        source_port = read_be16(data);
        destination_port = read_be16(data + 2);
        append_port(source, source_size, source_port);
        append_port(destination, destination_size, destination_port);
        snprintf(info, info_size, "flags=0x%02x window=%u",
                 data[13], (unsigned int)read_be16(data + 14));
    } else if (ip_protocol == 17) {
        if (length < 8) {
            snprintf(info, info_size, "UDP 头被截断");
            return;
        }
        source_port = read_be16(data);
        destination_port = read_be16(data + 2);
        append_port(source, source_size, source_port);
        append_port(destination, destination_size, destination_port);
        snprintf(info, info_size, "UDP length=%u",
                 (unsigned int)read_be16(data + 4));
    } else if (ip_protocol == 1 || ip_protocol == 58) {
        if (length < 2) {
            snprintf(info, info_size, "ICMP 头被截断");
            return;
        }
        snprintf(info, info_size, "type=%u code=%u", data[0], data[1]);
    } else {
        snprintf(info, info_size, "payload=%lu bytes", (unsigned long)length);
    }
}

static void decode_ipv4(const unsigned char *data,
                        size_t length,
                        char *source,
                        size_t source_size,
                        char *destination,
                        size_t destination_size,
                        char *protocol,
                        size_t protocol_size,
                        char *info,
                        size_t info_size)
{
    size_t header_length;
    uint16_t fragment;

    if (length < 20 || (data[0] >> 4) != 4) {
        snprintf(protocol, protocol_size, "IPv4");
        snprintf(info, info_size, "IPv4 头被截断或无效");
        return;
    }
    header_length = (size_t)(data[0] & 0x0f) * 4;
    if (header_length < 20 || header_length > length) {
        snprintf(protocol, protocol_size, "IPv4");
        snprintf(info, info_size, "IPv4 头长度无效");
        return;
    }

    format_ipv4(data + 12, source, source_size);
    format_ipv4(data + 16, destination, destination_size);
    fragment = read_be16(data + 6);
    if ((fragment & 0x1fffU) != 0) {
        snprintf(protocol, protocol_size, "IPv4");
        snprintf(info, info_size, "非首个分片 offset=%u",
                 (unsigned int)(fragment & 0x1fffU) * 8);
        return;
    }

    decode_transport(data[9], data + header_length, length - header_length,
                     source, source_size, destination, destination_size,
                     protocol, protocol_size, info, info_size);
}

static void decode_ipv6(const unsigned char *data,
                        size_t length,
                        char *source,
                        size_t source_size,
                        char *destination,
                        size_t destination_size,
                        char *protocol,
                        size_t protocol_size,
                        char *info,
                        size_t info_size)
{
    size_t offset = 40;
    unsigned int next_header;
    unsigned int extension_count = 0;

    if (length < 40 || (data[0] >> 4) != 6) {
        snprintf(protocol, protocol_size, "IPv6");
        snprintf(info, info_size, "IPv6 头被截断或无效");
        return;
    }

    format_ipv6(data + 8, source, source_size);
    format_ipv6(data + 24, destination, destination_size);
    next_header = data[6];

    while (extension_count++ < 8) {
        size_t extension_length;
        unsigned int following;

        if (next_header == 44) {
            uint16_t fragment;
            if (length - offset < 8) {
                snprintf(info, info_size, "IPv6 分片头被截断");
                return;
            }
            following = data[offset];
            fragment = read_be16(data + offset + 2);
            offset += 8;
            if ((fragment & 0xfff8U) != 0) {
                snprintf(protocol, protocol_size, "IPv6");
                snprintf(info, info_size, "非首个分片");
                return;
            }
            next_header = following;
            continue;
        }

        if (next_header == 0 || next_header == 43 || next_header == 60 ||
            next_header == 51) {
            if (length - offset < 2) {
                snprintf(info, info_size, "IPv6 扩展头被截断");
                return;
            }
            following = data[offset];
            if (next_header == 51) {
                extension_length = ((size_t)data[offset + 1] + 2) * 4;
            } else {
                extension_length = ((size_t)data[offset + 1] + 1) * 8;
            }
            if (extension_length < 8 || extension_length > length - offset) {
                snprintf(info, info_size, "IPv6 扩展头长度无效");
                return;
            }
            offset += extension_length;
            next_header = following;
            continue;
        }
        break;
    }

    if (extension_count > 8) {
        snprintf(protocol, protocol_size, "IPv6");
        snprintf(info, info_size, "IPv6 扩展头过多");
        return;
    }

    decode_transport(next_header, data + offset, length - offset,
                     source, source_size, destination, destination_size,
                     protocol, protocol_size, info, info_size);
}

static void decode_arp(const unsigned char *data,
                       size_t length,
                       char *source,
                       size_t source_size,
                       char *destination,
                       size_t destination_size,
                       char *protocol,
                       size_t protocol_size,
                       char *info,
                       size_t info_size)
{
    uint16_t operation;

    snprintf(protocol, protocol_size, "ARP");
    if (length < 28 || read_be16(data) != 1 || read_be16(data + 2) != 0x0800 ||
        data[4] != 6 || data[5] != 4) {
        snprintf(info, info_size, "不支持或被截断的 ARP 数据");
        return;
    }

    operation = read_be16(data + 6);
    format_ipv4(data + 14, source, source_size);
    format_ipv4(data + 24, destination, destination_size);
    if (operation == 1) {
        snprintf(info, info_size, "请求目标 MAC");
    } else if (operation == 2) {
        char mac[18];
        format_mac(data + 8, mac, sizeof(mac));
        snprintf(info, info_size, "应答 sender=%s", mac);
    } else {
        snprintf(info, info_size, "operation=%u", (unsigned int)operation);
    }
}

static void print_row(unsigned long long number,
                      const struct pcap_pkthdr *header,
                      const char *source,
                      const char *destination,
                      const char *protocol,
                      const char *info)
{
    char timestamp[32];
    struct tm local_time;
    time_t seconds = (time_t)header->ts.tv_sec;

    if (localtime_s(&local_time, &seconds) == 0) {
        strftime(timestamp, sizeof(timestamp), "%H:%M:%S", &local_time);
    } else {
        snprintf(timestamp, sizeof(timestamp), "--:--:--");
    }

    printf("%-8llu %s.%06ld %-7lu %-39s %-39s %-8s %s\n",
           number, timestamp, header->ts.tv_usec, (unsigned long)header->len,
           source, destination, protocol, info);
}

static void display_packet(unsigned long long number,
                           const struct pcap_pkthdr *header,
                           const unsigned char *data,
                           int link_type)
{
    char source[96] = "-";
    char destination[96] = "-";
    char protocol[16] = "UNKNOWN";
    char info[160] = "";
    size_t length = header->caplen;
    size_t offset = 0;
    uint16_t ether_type = 0;

    if (link_type == DLT_EN10MB) {
        if (length < 14) {
            snprintf(protocol, sizeof(protocol), "ETHER");
            snprintf(info, sizeof(info), "以太网头被截断");
            print_row(number, header, source, destination, protocol, info);
            return;
        }
        format_mac(data + 6, source, sizeof(source));
        format_mac(data, destination, sizeof(destination));
        ether_type = read_be16(data + 12);
        offset = 14;
        while ((ether_type == 0x8100 || ether_type == 0x88a8 || ether_type == 0x9100) &&
               offset == 14) {
            if (length - offset < 4) {
                snprintf(protocol, sizeof(protocol), "VLAN");
                snprintf(info, sizeof(info), "VLAN 头被截断");
                print_row(number, header, source, destination, protocol, info);
                return;
            }
            ether_type = read_be16(data + offset + 2);
            offset += 4;
        }
    } else if (link_type == DLT_NULL) {
        uint32_t family;
        if (length < 4) {
            snprintf(info, sizeof(info), "环回头被截断");
            print_row(number, header, source, destination, protocol, info);
            return;
        }
        memcpy(&family, data, sizeof(family));
        ether_type = family == (uint32_t)AF_INET ? 0x0800 :
                     (family == (uint32_t)AF_INET6 || family == 10) ? 0x86dd : 0;
        offset = 4;
    } else if (link_type == DLT_RAW || link_type == DLT_RAW_ALT) {
        if (length > 0) {
            ether_type = (data[0] >> 4) == 4 ? 0x0800 :
                         (data[0] >> 4) == 6 ? 0x86dd : 0;
        }
    } else {
        snprintf(protocol, sizeof(protocol), "DLT-%d", link_type);
        snprintf(info, sizeof(info), "暂不解析此链路类型");
        print_row(number, header, source, destination, protocol, info);
        return;
    }

    if (ether_type == 0x0800) {
        decode_ipv4(data + offset, length - offset,
                    source, sizeof(source), destination, sizeof(destination),
                    protocol, sizeof(protocol), info, sizeof(info));
    } else if (ether_type == 0x86dd) {
        decode_ipv6(data + offset, length - offset,
                    source, sizeof(source), destination, sizeof(destination),
                    protocol, sizeof(protocol), info, sizeof(info));
    } else if (ether_type == 0x0806) {
        decode_arp(data + offset, length - offset,
                   source, sizeof(source), destination, sizeof(destination),
                   protocol, sizeof(protocol), info, sizeof(info));
    } else {
        snprintf(protocol, sizeof(protocol), "0x%04x", ether_type);
        snprintf(info, sizeof(info), "payload=%lu bytes",
                 (unsigned long)(length - offset));
    }

    print_row(number, header, source, destination, protocol, info);
}

static pcap_if_t *select_interface(pcap_if_t *devices, int selected)
{
    pcap_if_t *device;
    int index = 1;

    for (device = devices; device != NULL; device = device->next) {
        if (index == selected) {
            return device;
        }
        ++index;
    }
    return NULL;
}

int main(int argc, char **argv)
{
    PcapAPI api;
    pcap_if_t *devices = NULL;
    pcap_if_t *device;
    pcap_if_t *current;
    pcap_t *capture = NULL;
    struct bpf_program filter_program;
    struct pcap_pkthdr *header;
    const unsigned char *packet;
    char error_buffer[PCAP_ERRBUF_SIZE];
    const char *filter = argc >= 3 ? argv[2] : NULL;
    unsigned long long packet_count = 0;
    int interface_count = 0;
    int selected = 0;
    int filter_compiled = 0;
    int result;
    int exit_code = 1;

    SetConsoleOutputCP(CP_UTF8);
    SetConsoleCP(CP_UTF8);
    setvbuf(stdout, NULL, _IOLBF, 0);

    if (argc == 2 && (strcmp(argv[1], "--help") == 0 ||
                      strcmp(argv[1], "-h") == 0 || strcmp(argv[1], "/?") == 0)) {
        print_usage(argv[0]);
        return 0;
    }
    if (argc > 3) {
        print_usage(argv[0]);
        return 2;
    }
    if (!load_pcap(&api)) {
        return 1;
    }

    printf("%s\n", api.pcap_lib_version());
    error_buffer[0] = '\0';
    if (api.pcap_findalldevs(&devices, error_buffer) == -1) {
        fprintf(stderr, "枚举抓包接口失败: %s\n", error_buffer);
        goto cleanup;
    }
    if (devices == NULL) {
        fprintf(stderr, "没有发现抓包接口。请确认 Npcap 驱动已安装。\n");
        goto cleanup;
    }

    printf("\n可用接口:\n");
    for (current = devices; current != NULL; current = current->next) {
        ++interface_count;
        printf("  %d. %s\n", interface_count,
               current->description != NULL ? current->description : current->name);
        if (current->description != NULL) {
            printf("     %s\n", current->name);
        }
    }

    if (argc >= 2) {
        char *end;
        long value = strtol(argv[1], &end, 10);
        if (*argv[1] != '\0' && *end == '\0' && value >= 1 && value <= interface_count) {
            selected = (int)value;
        }
    } else {
        printf("\n请选择接口编号 (1-%d): ", interface_count);
        if (scanf("%d", &selected) != 1) {
            selected = 0;
        }
    }

    device = select_interface(devices, selected);
    if (device == NULL) {
        fprintf(stderr, "接口编号无效: 必须是 1-%d。\n", interface_count);
        goto cleanup;
    }

    error_buffer[0] = '\0';
    capture = api.pcap_open_live(device->name, SNAP_LENGTH, 1, READ_TIMEOUT_MS, error_buffer);
    if (capture == NULL) {
        fprintf(stderr, "打开接口失败: %s\n请用管理员权限运行，并检查 Npcap 安装。\n",
                error_buffer);
        goto cleanup;
    }
    if (error_buffer[0] != '\0') {
        fprintf(stderr, "Npcap 警告: %s\n", error_buffer);
    }

    if (filter != NULL && filter[0] != '\0') {
        if (api.pcap_compile(capture, &filter_program, filter, 1, 0xffffffffU) == -1) {
            fprintf(stderr, "BPF 过滤器无效: %s\n", api.pcap_geterr(capture));
            goto cleanup;
        }
        filter_compiled = 1;
        if (api.pcap_setfilter(capture, &filter_program) == -1) {
            fprintf(stderr, "应用 BPF 过滤器失败: %s\n", api.pcap_geterr(capture));
            goto cleanup;
        }
    }

    if (!SetConsoleCtrlHandler(console_handler, TRUE)) {
        fprintf(stderr, "无法注册 Ctrl+C 处理器: %lu\n", GetLastError());
        goto cleanup;
    }

    printf("\n开始抓包: %s\n", device->description != NULL ? device->description : device->name);
    printf("过滤器: %s\n", filter != NULL && filter[0] != '\0' ? filter : "无");
    printf("按 Ctrl+C 停止。\n\n");
    printf("%-8s %-15s %-7s %-39s %-39s %-8s %s\n",
           "编号", "时间", "长度", "源地址", "目标地址", "协议", "信息");

    while (!g_stop) {
        result = api.pcap_next_ex(capture, &header, &packet);
        if (result == 1) {
            ++packet_count;
            display_packet(packet_count, header, packet, api.pcap_datalink(capture));
        } else if (result == 0) {
            continue;
        } else if (result == -1) {
            fprintf(stderr, "\n抓包失败: %s\n", api.pcap_geterr(capture));
            goto cleanup;
        } else if (result == -2) {
            break;
        }
    }

capture_finished:
    printf("\n已停止，共显示 %llu 个数据包。\n", packet_count);
    exit_code = 0;

cleanup:
    if (filter_compiled) {
        api.pcap_freecode(&filter_program);
    }
    if (capture != NULL) {
        api.pcap_close(capture);
    }
    if (devices != NULL) {
        api.pcap_freealldevs(devices);
    }
    if (api.module != NULL) {
        FreeLibrary(api.module);
    }
    return exit_code;
}
