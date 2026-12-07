/* Einsprung-Stubs für die Mess-DLL (AoW4-Plan 6.1), 23.11.2026.
 * Jeder Stub läuft am Funktionsanfang, VOR dem Prolog. Er darf nur rax, r10, r11 und die Flags verändern
 * (flüchtig und keine Argumentregister im MS-x64-ABI). rdx (2. Argument) wird für rdtsc gerettet.
 * Der Stack bleibt unangetastet, danach geht es per jmp in das MinHook-Trampolin, also ohne eigenen Frame:
 * Signatur, xmm-Argumente, Stack-Argumente und Exception-Unwinding bleiben exakt wie im Original. */
    .intel_syntax noprefix
    .text

/* RECORD id: schreibt {tsc, this(rcx), Rücksprungadresse, id|tid} in den Ringpuffer */
.macro RECORD_STUB id, label=stub_rec
    .globl \label\id
\label\id:
    mov     r11, rdx
    rdtsc
    shl     rdx, 32
    or      rax, rdx
    mov     rdx, r11
    mov     r10d, 1
    lock xadd QWORD PTR [rip + g_pos], r10
    and     r10, 0xFFFFF            /* 2^20 Einträge */
    shl     r10, 5                  /* 32 Byte pro Eintrag */
    lea     r11, [rip + g_ring]
    add     r10, r11
    mov     [r10], rax
    mov     [r10 + 8], rcx
    mov     r11, [rsp]
    mov     [r10 + 16], r11
    mov     r11, gs:[0x48]          /* TEB.ClientId.UniqueThread */
    shl     r11, 8
    or      r11, \id
    mov     [r10 + 24], r11
    jmp     QWORD PTR [rip + g_tramp + 8*\id]
.endm

/* COUNT id: zählt nur (für sehr häufig gerufene Funktionen) */
.macro COUNT_STUB id
    .globl stub_cnt\id
stub_cnt\id:
    lock inc QWORD PTR [rip + g_count + 8*\id]
    jmp     QWORD PTR [rip + g_tramp + 8*\id]
.endm

/* Ziel 0 mit Stack-Schnappschuss (v2): nach dem normalen Eintrag (rax = tsc) bis zu 32 KB ab rsp (v3) kopieren,
 * nur auf dem Hauptthread. rsi, rdi, rcx werden gerettet (Pushes unterhalb von rsp, vor dem jmp wieder entfernt). */
    .globl stub_rec0
stub_rec0:
    mov     r11, rdx
    rdtsc
    shl     rdx, 32
    or      rax, rdx
    mov     rdx, r11
    mov     r10d, 1
    lock xadd QWORD PTR [rip + g_pos], r10
    and     r10, 0xFFFFF
    shl     r10, 5
    lea     r11, [rip + g_ring]
    add     r10, r11
    mov     [r10], rax
    mov     [r10 + 8], rcx
    mov     r11, [rsp]
    mov     [r10 + 16], r11
    mov     r11, gs:[0x48]
    shl     r11, 8
    mov     [r10 + 24], r11         /* id 0 */
    shr     r11, 8
    cmp     r11, QWORD PTR [rip + g_main_tid]
    jne     2f
    mov     r10, rax                /* v3: höchstens ein Schnappschuss pro ~2 ms (Burst-Anfänge) */
    sub     r10, QWORD PTR [rip + g_last_snap]
    cmp     r10, 6000000
    jb      2f
    mov     QWORD PTR [rip + g_last_snap], rax
    push    rsi
    push    rdi
    push    rcx
    mov     r10d, 1
    lock xadd QWORD PTR [rip + g_spos], r10
    and     r10, 0x3FF              /* 1024 Schnappschüsse */
    imul    r10, r10, 32800
    lea     rdi, [rip + g_snap]
    add     rdi, r10
    lea     rsi, [rsp + 24]         /* rsp beim Eintritt */
    mov     [rdi], rax
    mov     [rdi + 8], rsi
    mov     rcx, gs:[0x08]          /* TEB.StackBase */
    sub     rcx, rsi
    cmp     rcx, 32768
    jbe     1f
    mov     ecx, 32768
1:
    mov     [rdi + 16], rcx
    mov     [rdi + 24], r11
    add     rdi, 32
    cld
    rep movsb
    pop     rcx
    pop     rdi
    pop     rsi
2:
    jmp     QWORD PTR [rip + g_tramp]

    COUNT_STUB  1
    COUNT_STUB  2
    RECORD_STUB 3

/* Ziel 4 (View-Update 0x14080f250): der Normalaufruf aus der Viewer-Schleife (Rücksprung 0x1408098d9, ~2.400x pro Frame)
 * wird nur gezählt, sonst entstehen ~4 MB/s Daten (23.11.: 914 MB in 12 min). Aufzeichnung nur für andere Aufrufer (Neuaufbau). */
    .globl stub_rec4
stub_rec4:
    mov     r10, 0x1408098d9
    cmp     QWORD PTR [rsp], r10
    jne     stub_rec4_full_4
    lock inc QWORD PTR [rip + g_count + 8*4]
    jmp     QWORD PTR [rip + g_tramp + 8*4]
    RECORD_STUB 4, stub_rec4_full_

/* Ziel 8 (v5): GCMViewer-Update 0x140809720, einmal pro Frame. rcx = Viewer-Objekt (Views ab +0x90, Anzahl +0x98).
 * Merkt sich den Zeiger für den Beobachter-Thread und schreibt einen normalen Eintrag. */
    .globl stub_rec8
stub_rec8:
    mov     QWORD PTR [rip + g_viewer], rcx
    lock inc QWORD PTR [rip + g_count + 8*8]    /* v11: Bildzähler für ui.csv */
    jmp     stub_rec8_full_8
    RECORD_STUB 8, stub_rec8_full_

/* Ziel 9 (v6): TGCMViewer::DestroyView(viewer=rcx, view=rdx) 0x1407e7370. Eintrag mit view statt this, dann
 * Stack-Schnappschuss (32 KB, höchstens einer pro 2 ms für dieses Ziel), egal auf welchem Thread. */
    .globl stub_rec9
stub_rec9:
    mov     r11, rdx
    rdtsc
    shl     rdx, 32
    or      rax, rdx
    mov     rdx, r11
    mov     r10d, 1
    lock xadd QWORD PTR [rip + g_pos], r10
    and     r10, 0xFFFFF
    shl     r10, 5
    lea     r11, [rip + g_ring]
    add     r10, r11
    mov     [r10], rax
    mov     [r10 + 8], rdx          /* view */
    mov     r11, [rsp]
    mov     [r10 + 16], r11
    mov     r11, gs:[0x48]
    shl     r11, 8
    or      r11, 9
    mov     [r10 + 24], r11
    mov     r10, rax
    sub     r10, QWORD PTR [rip + g_last_snap9]
    cmp     r10, 6000000
    jb      4f
    mov     QWORD PTR [rip + g_last_snap9], rax
    push    rsi
    push    rdi
    push    rcx
    mov     r10d, 1
    lock xadd QWORD PTR [rip + g_spos], r10
    and     r10, 0x3FF
    imul    r10, r10, 32800
    lea     rdi, [rip + g_snap]
    add     rdi, r10
    lea     rsi, [rsp + 24]
    mov     [rdi], rax
    mov     [rdi + 8], rsi
    mov     rcx, gs:[0x08]
    sub     rcx, rsi
    cmp     rcx, 32768
    jbe     3f
    mov     ecx, 32768
3:
    mov     [rdi + 16], rcx
    mov     [rdi + 24], r11         /* tid<<8 | 9 */
    add     rdi, 32
    cld
    rep movsb
    pop     rcx
    pop     rdi
    pop     rsi
4:
    jmp     QWORD PTR [rip + g_tramp + 8*9]

/* Proxy-Exporte von version.dll: Sprung in die echte DLL */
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
