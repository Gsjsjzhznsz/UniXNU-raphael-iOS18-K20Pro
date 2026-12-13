/*
 * Host test of the kernel geoblock lookup (xnu/patches-11215/sweet_geoblock_match.h) against a table generated from
 * sample-delegated-apnic.txt. run_tests.sh builds and runs it; GEOBLOCK_TABLE names the generated header.
 */
#include <arpa/inet.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

#include "sweet_geoblock_match.h"
#include GEOBLOCK_TABLE

#define N4 (sizeof(geoblock_cn_v4) / sizeof(geoblock_cn_v4[0]))
#define N6 (sizeof(geoblock_cn_v6) / sizeof(geoblock_cn_v6[0]))

static int failures;

static void
expect4(const char *text, int want)
{
	uint8_t a[4];
	int got;

	if (inet_pton(AF_INET, text, a) != 1) {
		printf("bad test address %s\n", text);
		failures++;
		return;
	}
	got = geoblock_addr4_blocked(geoblock_cn_v4, N4, a);
	if (got != want) {
		printf("FAIL %-28s blocked=%d, expected %d\n", text, got, want);
		failures++;
	}
}

static void
expect6(const char *text, int want)
{
	uint8_t a[16];
	int got;

	if (inet_pton(AF_INET6, text, a) != 1) {
		printf("bad test address %s\n", text);
		failures++;
		return;
	}
	got = geoblock_addr6_blocked(geoblock_cn_v4, N4, geoblock_cn_v6, N6, a);
	if (got != want) {
		printf("FAIL %-28s blocked=%d, expected %d\n", text, got, want);
		failures++;
	}
}

int
main(void)
{
	size_t i;

	/* merged and sorted, no overlap: what the binary search relies on */
	for (i = 0; i < N4; i++) {
		if (geoblock_cn_v4[i].lo > geoblock_cn_v4[i].hi || (i > 0 && geoblock_cn_v4[i].lo <= geoblock_cn_v4[i - 1].hi + 1u)) {
			printf("FAIL v4 table not sorted/merged at %zu\n", i);
			failures++;
		}
	}
	if (N4 != 4 || N6 != 3) {
		printf("FAIL expected 4 v4 and 3 v6 ranges after merging, got %zu and %zu\n", (size_t)N4, (size_t)N6);
		failures++;
	}

	/* 1.0.1.0/24 + 1.0.2.0/23 merge into 1.0.1.0 - 1.0.3.255 */
	expect4("1.0.0.255", 0);
	expect4("1.0.1.0", 1);
	expect4("1.0.2.17", 1);
	expect4("1.0.3.255", 1);
	expect4("1.0.4.0", 0);          /* HK */
	expect4("1.0.7.255", 0);
	expect4("1.0.8.0", 1);
	expect4("1.0.15.255", 1);
	expect4("1.0.16.0", 0);
	/* 768 addresses: not a power of two */
	expect4("1.1.0.0", 1);
	expect4("1.1.2.255", 1);
	expect4("1.1.3.0", 0);
	expect4("1.1.64.1", 0);         /* JP */
	expect4("10.0.0.1", 0);         /* available */
	expect4("10.0.1.1", 0);         /* reserved */
	expect4("223.255.253.255", 1);
	expect4("223.255.254.0", 0);
	expect4("0.0.0.0", 0);
	expect4("255.255.255.255", 0);
	expect4("8.8.8.8", 0);
	expect4("192.168.7.2", 0);      /* the USB link */

	/* two adjacent /35 merge: 2001:250:: - 2001:250:3fff:ffff:... */
	expect6("2001:250::1", 1);
	expect6("2001:250:3fff:ffff:ffff:ffff:ffff:ffff", 1);
	expect6("2001:250:4000::", 0);
	expect6("2001:24f:ffff:ffff:ffff:ffff:ffff:ffff", 0);
	expect6("240e::", 1);
	expect6("240e:fff:ffff:ffff:ffff:ffff:ffff:ffff", 1);
	expect6("240e:1000::", 0);
	expect6("2400:da00::1", 1);     /* extended-format record */
	expect6("2001:288::1", 0);      /* TW */
	expect6("2606:4700:4700::1111", 0);
	expect6("fe80::1", 0);
	expect6("::1", 0);
	/* IPv4 carried in IPv6 */
	expect6("64:ff9b::1.0.1.1", 1);
	expect6("64:ff9b::8.8.8.8", 0);
	expect6("64:ff9b:1::1.0.1.1", 0);  /* not the well-known /96 */
	expect6("2002:0101:0101::1", 1);   /* 6to4 of 1.1.1.1 */
	expect6("2002:0808:0808::1", 0);
	expect6("::ffff:1.0.1.1", 0);      /* v4-mapped never appears on the wire */

	if (failures) {
		printf("%d failure(s)\n", failures);
		return 1;
	}
	printf("all geoblock lookup checks passed (%zu v4 ranges, %zu v6 ranges)\n", (size_t)N4, (size_t)N6);
	return 0;
}
