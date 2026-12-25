/*
 * Minimal static 32-bit ARM (armv7s / AArch32 EL0) Mach-O PID 1 bring-up probe
 * for XNU 4570.1.46 on Xiaomi Redmi 4X (santoni).
 *
 * Exercises:
 *   1. AArch32 EL0 entry from 64-bit XNU (SPSR_EL1.M[4]=1, ARM mode)
 *   2. 32-bit BSD syscall via svc #0x80 (SYS_write = 4 in r12)
 *   3. 32-bit Mach fast-trap via svc #0x80 (mach_absolute_time = -3 in r12,
 *      returning 64-bit timestamp across r0:r1)
 *   4. Clean loop/sleep to prove exception_return -> AArch32 EL0 works repeatedly.
 */
	.syntax unified
	.arm
	.text
	.align 2
	.globl _start
_start:
	/* write(1, Lmsg, Lmsg_end - Lmsg) via Darwin 32-bit BSD syscall (r12 = 4) */
	mov	r0, #1
	adr	r1, Lmsg
	movw	r2, #:lower16:(Lmsg_end - Lmsg)
	mov	r12, #4
	svc	#0x80

	/* mach_absolute_time() via Darwin 32-bit Mach trap (r12 = -3) */
	mvn	r12, #2			/* r12 = -3 */
	svc	#0x80
	/* r0 = low 32 bits, r1 = high 32 bits of mach_absolute_time() */

	/* Keep PID 1 alive (exit would panic XNU with "init died") */
1:
	nop
	b	1b

	.align 2
Lmsg:
	.ascii "[santoni-ios10] AArch32 EL0 32-bit PID 1 alive!\n"
Lmsg_end:
