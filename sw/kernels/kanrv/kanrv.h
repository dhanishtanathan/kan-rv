/* KAN-RV instruction intrinsics (custom-0, emitted with .insn).
 * Encodings and semantics: docs/isa-spec.md. */
#ifndef KANRV_INTRIN_H
#define KANRV_INTRIN_H
#include <stdint.h>

static inline void kan_wtab(int32_t addr, int32_t data)
{
    __asm__ volatile(".insn r 0x0b, 0, 0, x0, %0, %1" : : "r"(addr), "r"(data));
}
static inline int32_t kan_bas(int32_t x, int32_t inp)
{
    int32_t r;
    __asm__ volatile(".insn r 0x0b, 1, 0, %0, %1, %2" : "=r"(r) : "r"(x), "r"(inp));
    return r;
}
static inline int32_t kan_edge(int32_t acc, int32_t edge)
{
    int32_t r;
    __asm__ volatile(".insn r 0x0b, 2, 0, %0, %1, %2" : "=r"(r) : "r"(acc), "r"(edge));
    return r;
}
static inline int32_t kan_node(int32_t s, int32_t node)
{
    int32_t r;
    __asm__ volatile(".insn r 0x0b, 3, 0, %0, %1, %2" : "=r"(r) : "r"(s), "r"(node));
    return r;
}
#endif
