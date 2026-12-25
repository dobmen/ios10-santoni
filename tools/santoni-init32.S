/*
 * Minimal static 32-bit ARM (armv7s / AArch32 EL0) Mach-O PID 1 bring-up probe
 * for XNU 4570.1.46 on Xiaomi Redmi 4X (santoni).
 *
 * Exercises:
 *   1. AArch32 EL0 entry from 64-bit XNU (SPSR_EL1.M[4]=1, ARM mode)
 *   2. 32-bit BSD SYS_open ("/dev/console", O_RDWR=2, 0) via svc #0x80 (r12 = 5)
 *   3. 32-bit BSD SYS_write (fd, msg, len) via svc #0x80 (r12 = 4)
 *   4. 32-bit Mach fast-trap mach_absolute_time() via svc #0x80 (r12 = -3)
 *   5. Second SYS_write confirming clean exception_return back to AArch32 EL0
 */
	.syntax unified
	.arm
	.text
	.align 2
	.globl _start
_start:
	/* fd = open("/dev/console", O_RDWR=2, 0) -> Darwin 32-bit SYS_open = 5 */
	adr	r0, Lconsole
	mov	r1, #2
	mov	r2, #0
	mov	r12, #5
	svc	#0x80
	mov	r4, r0			/* save console fd (fallback to 1 on carry/error) */
	bcs	1f
	b	2f
1:
	mov	r4, #1
2:
	/* write(fd, Lmsg1, len) -> Darwin 32-bit SYS_write = 4 */
	mov	r0, r4
	adr	r1, Lmsg1
	movw	r2, #:lower16:(Lmsg1_end - Lmsg1)
	mov	r12, #4
	svc	#0x80

	/* mach_absolute_time() -> Darwin 32-bit Mach trap = -3 (returns r0:r1) */
	mvn	r12, #2
	svc	#0x80

	/* write(fd, Lmsg2, len) proving return from 32-bit Mach trap succeeded */
	mov	r0, r4
	adr	r1, Lmsg2
	movw	r2, #:lower16:(Lmsg2_end - Lmsg2)
	mov	r12, #4
	svc	#0x80

	/* Keep PID 1 alive (exiting PID 1 panics XNU) */
3:
	nop
	b	3b

	.align 2
Lconsole:
	.asciz "/dev/console"
	.align 2
Lmsg1:
	.ascii "[santoni-ios10] AArch32 EL0 32-bit PID 1 alive!\n"
Lmsg1_end:
	.align 2
Lmsg2:
	.ascii "[santoni-ios10] AArch32 mach_absolute_time() OK!\n"
Lmsg2_end:
