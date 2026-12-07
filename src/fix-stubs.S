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
