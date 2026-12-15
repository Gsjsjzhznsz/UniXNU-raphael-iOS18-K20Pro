/*
 * sweet_usbctl: control the phone from the PC over the USB link, for unattended testing.
 *
 * Commands (one UDP datagram each, to port 5141 of the phone, 192.168.7.2 on the USB link):
 *     SWEETCTL <key> ping          answer "OK pong"
 *     SWEETCTL <key> reboot        reboot normally
 *     SWEETCTL <key> bootloader    reboot into the bootloader (fastboot); "fastboot" is the same
 *     SWEETCTL <key> recovery      reboot into recovery
 *     SWEETCTL <key> poweroff      shut down and switch off; "shutdown" is the same
 * The phone answers "OK <command>" or "ERR <reason>" to the sender before acting. PC side: tools/raphael/phonectl.py.
 *
 * A command is accepted only when ALL of these hold:
 *   - the boot-arg sweetctl=<key> is set (8..64 characters of [A-Za-z0-9._-]); without it the listener never starts;
 *   - the datagram arrived on the USB interface ue0 (IP_RECVIF), from 192.168.7.1 (the PC end of the link);
 *   - the key matches (compared in constant time).
 * So nothing on Wi-Fi, and no process on the phone itself, can trigger it.
 *
 * reboot/bootloader/recovery set kern.sweet_reboot_mode (bsd/dev/sweet_reboot.c, patch 0137) and call
 * reboot_kernel(RB_AUTOBOOT): the normal shutdown (processes told, file systems synced and unmounted), then the
 * PS_HOLD reset with the reboot reason.
 *
 * poweroff calls reboot_kernel(RB_HALT). This board had no power-off at all (a halt only spun), so this file installs
 * PE_halt_restart, which the platform expert calls last for kPEHaltCPU, to issue PSCI SYSTEM_OFF. That also makes the
 * iOS "slide to power off" really switch the phone off. Boot-arg sweetpoweroff=0 keeps the old halt.
 *
 * Related, already in the tree: boot-arg sweetreboot=bootloader makes a kernel panic reset into fastboot (0137).
 * All logs start with "SWEET USBCTL:".
 */
#include <sys/param.h>
#include <sys/systm.h>
#include <sys/errno.h>
#include <sys/socket.h>
#include <sys/kpi_socket.h>
#include <sys/reboot.h>
#include <sys/sysctl.h>
#include <net/if_dl.h>
#include <netinet/in.h>
#include <kern/thread.h>
#include <IOKit/IOLib.h>
#include <IOKit/IOPlatformExpert.h>     /* PE_halt_restart, kPEHaltCPU (C-safe: its C++ parts are under __cplusplus) */
#include <pexpert/pexpert.h>
#include <sys/sweet_usbctl.h>

#if defined(__arm64__)

extern int reboot_kernel(int howto, char *message);    /* sys/reboot.h, XNU_KERNEL_PRIVATE */
extern void delay(int usec);
/* bsd/kern/kern_newsysctl.c; no header declares it for this file (bsd/sys/sysctl.h has only the user-space one) */
extern int kernel_sysctlbyname(const char *name, void *oldp, size_t *oldlenp, void *newp, size_t newlen);

static char usbctl_key[65];
static size_t usbctl_keylen;
static uint32_t usbctl_poweroff = 1;
static int (*usbctl_prev_halt)(unsigned int type);
static char usbctl_reboot_msg[] = "sweetctl over USB";

/* PSCI SYSTEM_OFF (SMCCC 1.0, function 0x84000008), the same conduit sweet_reboot.c uses for SYSTEM_RESET. */
static void
usbctl_psci_system_off(void)
{
	register uint64_t x0 __asm__("x0") = 0x84000008ULL;

	__asm__ volatile ("smc #0" : "+r"(x0) : : "x1", "x2", "x3", "x4", "x5", "x6", "x7",
	    "x8", "x9", "x10", "x11", "x12", "x13", "x14", "x15", "x16", "x17", "cc", "memory");
}

static int
usbctl_halt_restart(unsigned int type)
{
	if (type == kPEHaltCPU && usbctl_poweroff != 0) {
		printf("SWEET USBCTL: halt -> PSCI SYSTEM_OFF\n");
		usbctl_psci_system_off();
		delay(2000 * 1000);
		printf("SWEET USBCTL: PSCI SYSTEM_OFF returned, halting as before\n");
	}
	return usbctl_prev_halt != NULL ? usbctl_prev_halt(type) : -1;
}

static int
usbctl_key_valid(const char *k, size_t n)
{
	size_t i;

	if (n < 8 || n > 64) {
		return 0;
	}
	for (i = 0; i < n; i++) {
		char c = k[i];
		if (!((c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z') || (c >= '0' && c <= '9') ||
		    c == '.' || c == '_' || c == '-')) {
			return 0;
		}
	}
	return 1;
}

/* Constant time in the length of the configured key. */
static int
usbctl_key_matches(const char *k, size_t n)
{
	size_t i;
	unsigned int diff = (n != usbctl_keylen) ? 1u : 0u;

	for (i = 0; i < usbctl_keylen; i++) {
		diff |= (unsigned int)(unsigned char)(usbctl_key[i] ^ (i < n ? k[i] : 0));
	}
	return diff == 0;
}

static void
usbctl_reply(socket_t so, struct sockaddr_in *to, const char *text)
{
	struct iovec iov;
	struct msghdr msg;
	size_t sent = 0;

	iov.iov_base = (void *)(uintptr_t)text;
	iov.iov_len = strlen(text);
	bzero(&msg, sizeof(msg));
	msg.msg_name = to;
	msg.msg_namelen = sizeof(*to);
	msg.msg_iov = &iov;
	msg.msg_iovlen = 1;
	(void)sock_send(so, &msg, 0, &sent);
}

/* 1 if the control data says the datagram came in on ue0. */
static int
usbctl_from_usb(struct msghdr *msg)
{
	struct cmsghdr *cm;
	struct sockaddr_dl sdl;
	size_t len;

	for (cm = CMSG_FIRSTHDR(msg); cm != NULL; cm = CMSG_NXTHDR(msg, cm)) {
		if (cm->cmsg_level != IPPROTO_IP || cm->cmsg_type != IP_RECVIF || cm->cmsg_len <= CMSG_LEN(0)) {
			continue;
		}
		len = (size_t)cm->cmsg_len - (size_t)CMSG_LEN(0);
		bzero(&sdl, sizeof(sdl));
		memcpy(&sdl, CMSG_DATA(cm), len < sizeof(sdl) ? len : sizeof(sdl));
		return sdl.sdl_nlen == 3 && memcmp(sdl.sdl_data, "ue0", 3) == 0;
	}
	return 0;
}

static int
usbctl_open(socket_t *out)
{
	socket_t so = NULL;
	struct sockaddr_in me;
	int on = 1;

	if (sock_socket(PF_INET, SOCK_DGRAM, IPPROTO_UDP, NULL, NULL, &so) != 0) {
		return -1;
	}
	bzero(&me, sizeof(me));
	me.sin_len = sizeof(me);
	me.sin_family = AF_INET;
	me.sin_port = htons(5141);
	me.sin_addr.s_addr = htonl(INADDR_ANY);
	if (sock_setsockopt(so, IPPROTO_IP, IP_RECVIF, &on, sizeof(on)) != 0 ||
	    sock_bind(so, (struct sockaddr *)&me) != 0) {
		sock_close(so);
		return -1;
	}
	*out = so;
	return 0;
}

/* The command after "SWEETCTL <key> ", or NULL when the line is not for us. */
static const char *
usbctl_parse(char *line, size_t n)
{
	char *key, *cmd;

	while (n > 0 && (line[n - 1] == '\n' || line[n - 1] == '\r' || line[n - 1] == ' ')) {
		n--;
	}
	line[n] = '\0';
	if (strncmp(line, "SWEETCTL ", 9) != 0) {
		return NULL;
	}
	key = line + 9;
	cmd = strchr(key, ' ');
	if (cmd == NULL) {
		return NULL;
	}
	*cmd++ = '\0';
	if (!usbctl_key_matches(key, strlen(key))) {
		return NULL;
	}
	return cmd;
}

static void
usbctl_act(socket_t so, struct sockaddr_in *from, const char *cmd)
{
	const char *mode = NULL;
	int howto = RB_AUTOBOOT;
	char reply[48];
	int err;

	if (strcmp(cmd, "ping") == 0) {
		usbctl_reply(so, from, "OK pong\n");
		return;
	} else if (strcmp(cmd, "reboot") == 0) {
		mode = "normal";
	} else if (strcmp(cmd, "bootloader") == 0 || strcmp(cmd, "fastboot") == 0) {
		mode = "bootloader";
	} else if (strcmp(cmd, "recovery") == 0) {
		mode = "recovery";
	} else if (strcmp(cmd, "poweroff") == 0 || strcmp(cmd, "shutdown") == 0) {
		if (usbctl_poweroff == 0) {
			usbctl_reply(so, from, "ERR poweroff disabled (boot-arg sweetpoweroff=0)\n");
			return;
		}
		howto = RB_HALT;
	} else {
		usbctl_reply(so, from, "ERR unknown command\n");
		return;
	}
	if (mode != NULL) {
		/* Through the sysctl of sweet_reboot.c: a failure leaves no doubt about where the phone would land. */
		err = kernel_sysctlbyname("kern.sweet_reboot_mode", NULL, NULL, (void *)(uintptr_t)mode, strlen(mode) + 1);
		if (err != 0) {
			snprintf(reply, sizeof(reply), "ERR reboot mode not set (%d)\n", err);
			usbctl_reply(so, from, reply);
			return;
		}
	}
	snprintf(reply, sizeof(reply), "OK %s\n", cmd);
	usbctl_reply(so, from, reply);
	printf("SWEET USBCTL: %s requested over USB\n", cmd);
	IOSleep(300);           /* let the answer leave before the link goes down */
	(void)reboot_kernel(howto, usbctl_reboot_msg);
}

static void
usbctl_thread(__unused void *arg, __unused wait_result_t wr)
{
	socket_t so = NULL;
	struct sockaddr_in from;
	struct iovec iov;
	struct msghdr msg;
	char buf[160];
	union {
		struct cmsghdr hdr;
		char space[128];
	} ctl;
	size_t n;
	const char *cmd;

	for (;;) {
		if (so == NULL) {
			if (usbctl_open(&so) != 0) {
				so = NULL;
				IOSleep(2000);          /* networking may not be up yet */
				continue;
			}
			printf("SWEET USBCTL: listening on UDP 5141 (ue0, from 192.168.7.1 only)\n");
		}
		bzero(&from, sizeof(from));
		bzero(&ctl, sizeof(ctl));
		iov.iov_base = buf;
		iov.iov_len = sizeof(buf) - 1;
		bzero(&msg, sizeof(msg));
		msg.msg_name = &from;
		msg.msg_namelen = sizeof(from);
		msg.msg_iov = &iov;
		msg.msg_iovlen = 1;
		msg.msg_control = &ctl;
		msg.msg_controllen = sizeof(ctl);
		n = 0;
		if (sock_receive(so, &msg, 0, &n) != 0) {
			sock_close(so);
			so = NULL;
			IOSleep(1000);
			continue;
		}
		if (n == 0 || n >= sizeof(buf) || from.sin_family != AF_INET ||
		    ntohl(from.sin_addr.s_addr) != 0xc0a80701u || !usbctl_from_usb(&msg)) {
			continue;               /* not from the PC over USB: no answer at all */
		}
		cmd = usbctl_parse(buf, n);
		if (cmd == NULL) {
			printf("SWEET USBCTL: rejected a datagram (bad format or key)\n");
			continue;
		}
		usbctl_act(so, &from, cmd);
	}
}

void
sweet_usbctl_init(void)
{
	thread_t thread;

	(void)PE_parse_boot_argn("sweetpoweroff", &usbctl_poweroff, sizeof(usbctl_poweroff));
	if (usbctl_poweroff != 0) {
		usbctl_prev_halt = PE_halt_restart;
		PE_halt_restart = usbctl_halt_restart;
	}
	printf("SWEET USBCTL: power off on halt %s\n", usbctl_poweroff ? "on (PSCI SYSTEM_OFF)" : "off (sweetpoweroff=0)");

	if (!PE_parse_boot_argn("sweetctl", usbctl_key, sizeof(usbctl_key))) {
		printf("SWEET USBCTL: no boot-arg sweetctl=<key>: USB control off\n");
		return;
	}
	usbctl_keylen = strlen(usbctl_key);     /* PE_parse_boot_argn terminates the copy */
	if (!usbctl_key_valid(usbctl_key, usbctl_keylen)) {
		bzero(usbctl_key, sizeof(usbctl_key));
		usbctl_keylen = 0;
		printf("SWEET USBCTL: sweetctl key must be 8..64 of [A-Za-z0-9._-]: USB control off\n");
		return;
	}
	if (kernel_thread_start(usbctl_thread, NULL, &thread) == KERN_SUCCESS) {
		thread_deallocate(thread);
	} else {
		printf("SWEET USBCTL: no thread: USB control off\n");
	}
}

#else /* !__arm64__ */

void
sweet_usbctl_init(void)
{
}

#endif /* __arm64__ */
