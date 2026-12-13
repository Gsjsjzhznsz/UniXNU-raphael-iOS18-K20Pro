/*
 * Phone control over the USB link (bsd/dev/sweet_usbctl.c), staged as bsd/sys/sweet_usbctl.h by patch 0303.
 */
#ifndef _SYS_SWEET_USBCTL_H_
#define _SYS_SWEET_USBCTL_H_

#include <sys/cdefs.h>

__BEGIN_DECLS
/* Called once from bsd_init: installs the power-off path and, with boot-arg sweetctl=<key>, the command listener. */
void sweet_usbctl_init(void);
__END_DECLS

#endif /* _SYS_SWEET_USBCTL_H_ */
