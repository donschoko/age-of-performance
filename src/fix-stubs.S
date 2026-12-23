/* Proxy exports of version.dll for the fix DLL (fix.c): jump into the real system DLL. */
    .intel_syntax noprefix
    .text
.macro PROXY name, idx
    .globl proxy_\name
proxy_\name:
    jmp     QWORD PTR [rip + g_real + 8*\idx]
.endm
    PROXY GetFileVersionInfoA, 0
    PROXY GetFileVersionInfoExA, 1
    PROXY GetFileVersionInfoExW, 2
    PROXY GetFileVersionInfoSizeA, 3
    PROXY GetFileVersionInfoSizeExA, 4
    PROXY GetFileVersionInfoSizeExW, 5
    PROXY GetFileVersionInfoSizeW, 6
    PROXY GetFileVersionInfoW, 7
    PROXY VerFindFileA, 8
    PROXY VerFindFileW, 9
    PROXY VerInstallFileA, 10
    PROXY VerInstallFileW, 11
    PROXY VerQueryValueA, 12
    PROXY VerQueryValueW, 13

/* Startup fix (fix.c, part 5): replaces the append code inside the game function. Reached by a jump in the middle of the
 * function: r13 = render context, rbx = new command, rsp aligned with room for call arguments. The code behind it expects
 * rbp = 0 and reloads all volatile registers. */
    .globl tl_stub
tl_stub:
    mov     rcx, r13
    mov     rdx, rbx
    call    tl_append
    xor     ebp, ebp
    jmp     QWORD PTR [rip + g_tl_resume]

/* Pool search fix (fix.c, part 7): replaces "mov ebx,[rsp+0xd8]" in EVirtualPoolT::Allocate, reached when the free range that
 * starts at slot r14 is blocked by the used slot eax. The original goes on with the next free slot (r14 + 1 ...), which runs
 * into the same used slot again. Every start up to eax is blocked by it, so continue behind eax.
 * State of the three nested search loops: r9 = free slots left in the current word, esi = 64 * index of that word,
 * rdi = words left in the current group of 64 words (r12 = current one), [rsp+0x30] = index of the group.
 * rax, rcx, rdx, r8, r10 are free here. The code behind it goes to the next slot, word or group if r9 / rdi is 0. */
    .globl vp_skip
vp_skip:
    mov     ebx, DWORD PTR [rsp+0xd8]
    mov     ecx, eax
    mov     edx, esi
    xor     ecx, edx
    test    ecx, 0xffffffc0
    jnz     1f
    mov     ecx, eax                    /* same word: drop all starts up to eax */
    mov     rdx, -2
    shl     rdx, cl
    and     r9, rdx
    jmp     QWORD PTR [rip + g_vp_resume]
1:  xor     r9d, r9d                    /* later word: leave this word */
    test    ecx, 0xfffff000
    jnz     2f
    mov     ecx, eax                    /* same group: go on with the word of eax */
    shr     ecx, 6
    mov     rdx, -1
    shl     rdx, cl
    and     rdi, rdx
    jmp     QWORD PTR [rip + g_vp_resume]
2:  xor     edi, edi                    /* later group: the outer loop adds 1 to the index */
    mov     ecx, eax
    shr     ecx, 12
    dec     ecx
    mov     QWORD PTR [rsp+0x30], rcx
    jmp     QWORD PTR [rip + g_vp_resume]
