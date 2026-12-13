/*
 * The mainland-China IP filter (bsd/dev/sweet_geoblock.c), staged as bsd/sys/sweet_geoblock.h by patch 0302.
 */
#ifndef _SYS_SWEET_GEOBLOCK_H_
#define _SYS_SWEET_GEOBLOCK_H_

#include <sys/cdefs.h>

__BEGIN_DECLS
/* Called once from bsd_init (after devfs is mounted); boot-arg geoblock=0 leaves the filter off. */
void sweet_geoblock_init(void);
__END_DECLS

#endif /* _SYS_SWEET_GEOBLOCK_H_ */
