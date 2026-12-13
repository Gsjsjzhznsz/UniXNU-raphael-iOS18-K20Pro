/*
 * sweet_geoblock: drop all IP traffic from and to mainland China (APNIC country code CN), IPv4 and IPv6, both ways.
 *
 * Two kernel IP filters (netinet/kpi_ipfilter.h), registered once from bsd_init:
 *   - input:  a packet whose SOURCE address is in the table is dropped before any socket sees it, so nothing in
 *             mainland China can open a connection to the phone (SSH included) or answer one;
 *   - output: a packet whose DESTINATION address is in the table is dropped and the sender gets EPERM, so the phone
 *             cannot connect to mainland China.
 * IPv6 destinations/sources that embed an IPv4 address (NAT64 64:ff9b::/96, 6to4 2002::/16) are checked against the
 * IPv4 table as well.
 *
 * The table (sweet_geoblock_cn.h) is generated at build time from APNIC's delegated statistics by
 * tools/geoblock/mk_geoblock_cn.py (xnu.yml); the build stops if it is missing or implausibly small.
 *
 * On by default. boot-arg geoblock=0 turns it off. Status and counters:
 *   sysctl kern.sweet_geoblock               1 = both filters attached, 0 = off or attach failed (see the console)
 *   sysctl kern.sweet_geoblock_dropped_in    packets dropped on input
 *   sysctl kern.sweet_geoblock_dropped_out   packets dropped on output
 *   sysctl kern.sweet_geoblock_v4_ranges / _v6_ranges / _source   what the table holds
 *
 * Scope: these filters sit in ip_input/ip_output and ip6_input/ip6_output, which is where BSD sockets traffic flows.
 * Whether a Skywalk user-space networking path on this port can reach the driver without passing them has not been
 * checked on the phone; docs/GEOBLOCK.md has the on-device test.
 */
#include <sys/types.h>
#include <sys/systm.h>
#include <sys/errno.h>
#include <sys/sysctl.h>
#include <sys/kpi_mbuf.h>
#include <netinet/in.h>
#include <netinet/kpi_ipfilter.h>
#include <pexpert/pexpert.h>
#include <os/atomic_private.h>
#include <sys/sweet_geoblock.h>
#include "sweet_geoblock_match.h"
#include "sweet_geoblock_cn.h"

static int geoblock_enabled;
static uint64_t geoblock_dropped_in;
static uint64_t geoblock_dropped_out;
static unsigned int geoblock_v4_ranges = (unsigned int)(sizeof(geoblock_cn_v4) / sizeof(geoblock_cn_v4[0]));
static unsigned int geoblock_v6_ranges = (unsigned int)(sizeof(geoblock_cn_v6) / sizeof(geoblock_cn_v6[0]));
static char geoblock_source[] = GEOBLOCK_CN_SOURCE;
static ipfilter_t geoblock_ref4;
static ipfilter_t geoblock_ref6;

SYSCTL_INT(_kern, OID_AUTO, sweet_geoblock, CTLFLAG_RD | CTLFLAG_LOCKED,
    &geoblock_enabled, 0, "mainland-China IP filter: 1 = active");
SYSCTL_QUAD(_kern, OID_AUTO, sweet_geoblock_dropped_in, CTLFLAG_RD | CTLFLAG_LOCKED,
    &geoblock_dropped_in, "packets from mainland China dropped");
SYSCTL_QUAD(_kern, OID_AUTO, sweet_geoblock_dropped_out, CTLFLAG_RD | CTLFLAG_LOCKED,
    &geoblock_dropped_out, "packets to mainland China dropped");
SYSCTL_UINT(_kern, OID_AUTO, sweet_geoblock_v4_ranges, CTLFLAG_RD | CTLFLAG_LOCKED,
    &geoblock_v4_ranges, 0, "IPv4 ranges in the table");
SYSCTL_UINT(_kern, OID_AUTO, sweet_geoblock_v6_ranges, CTLFLAG_RD | CTLFLAG_LOCKED,
    &geoblock_v6_ranges, 0, "IPv6 ranges in the table");
SYSCTL_STRING(_kern, OID_AUTO, sweet_geoblock_source, CTLFLAG_RD | CTLFLAG_LOCKED,
    geoblock_source, 0, "where the table came from");

/* The lookups themselves are in sweet_geoblock_match.h, which tools/geoblock/tests/ runs on the host. */
static int
geoblock_match_v4(const uint8_t *addr)
{
	return geoblock_addr4_blocked(geoblock_cn_v4, geoblock_v4_ranges, addr);
}

static int
geoblock_match_v6(const uint8_t *addr)
{
	return geoblock_addr6_blocked(geoblock_cn_v4, geoblock_v4_ranges, geoblock_cn_v6, geoblock_v6_ranges, addr);
}

/* The filters get the packet with the IP header first: IPv4 source at 12, destination at 16; IPv6 at 8 and 24. */
static errno_t
geoblock_in4(__unused void *cookie, mbuf_t *data, __unused int offset, __unused u_int8_t protocol)
{
	uint8_t addr[4];

	if (mbuf_copydata(*data, 12, sizeof(addr), addr) != 0 || !geoblock_match_v4(addr)) {
		return 0;
	}
	os_atomic_inc(&geoblock_dropped_in, relaxed);
	return EPERM;           /* not EJUSTRETURN: the caller frees the packet */
}

static errno_t
geoblock_out4(__unused void *cookie, mbuf_t *data, __unused ipf_pktopts_t options)
{
	uint8_t addr[4];

	if (mbuf_copydata(*data, 16, sizeof(addr), addr) != 0 || !geoblock_match_v4(addr)) {
		return 0;
	}
	os_atomic_inc(&geoblock_dropped_out, relaxed);
	return EPERM;
}

static errno_t
geoblock_in6(__unused void *cookie, mbuf_t *data, __unused int offset, __unused u_int8_t protocol)
{
	uint8_t addr[16];

	if (mbuf_copydata(*data, 8, sizeof(addr), addr) != 0 || !geoblock_match_v6(addr)) {
		return 0;
	}
	os_atomic_inc(&geoblock_dropped_in, relaxed);
	return EPERM;
}

static errno_t
geoblock_out6(__unused void *cookie, mbuf_t *data, __unused ipf_pktopts_t options)
{
	uint8_t addr[16];

	if (mbuf_copydata(*data, 24, sizeof(addr), addr) != 0 || !geoblock_match_v6(addr)) {
		return 0;
	}
	os_atomic_inc(&geoblock_dropped_out, relaxed);
	return EPERM;
}

static const struct ipf_filter geoblock_filter4 = {
	.cookie = NULL,
	.name = "sweet.geoblock.cn.v4",
	.ipf_input = geoblock_in4,
	.ipf_output = geoblock_out4,
	.ipf_detach = NULL,
};

static const struct ipf_filter geoblock_filter6 = {
	.cookie = NULL,
	.name = "sweet.geoblock.cn.v6",
	.ipf_input = geoblock_in6,
	.ipf_output = geoblock_out6,
	.ipf_detach = NULL,
};

void
sweet_geoblock_init(void)
{
	uint32_t on = 1;
	errno_t e4, e6;

	(void)PE_parse_boot_argn("geoblock", &on, sizeof(on));
	if (on == 0) {
		printf("SWEET GEOBLOCK: OFF (boot-arg geoblock=0): traffic to and from mainland China is NOT filtered\n");
		return;
	}
	e4 = ipf_addv4(&geoblock_filter4, &geoblock_ref4);
	e6 = ipf_addv6(&geoblock_filter6, &geoblock_ref6);
	geoblock_enabled = (e4 == 0 && e6 == 0) ? 1 : 0;
	printf("SWEET GEOBLOCK: %s (v4 filter %d, v6 filter %d), %u IPv4 + %u IPv6 ranges, %s\n",
	    geoblock_enabled ? "active" : "NOT ACTIVE", e4, e6, geoblock_v4_ranges, geoblock_v6_ranges, geoblock_source);
}
