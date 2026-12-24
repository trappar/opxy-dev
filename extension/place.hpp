// Where a stock address is in this build. Open-XY's full memory build moves the stock OS's SDRAM: by one shift for
// the data and one for the code the dev mod names. Every such address goes through place(); L2 (0x08...) stays.
#pragma once
#include <opxy/extension/Extension.hpp>

namespace opxy { namespace extensions { namespace opxy_dev {
struct Move { u32 from, end, to; };
// As Open-XY's profiles/opxy-1.2.1-full-memory.json lists them (tests/test_place.py compares).
const Move moves[] = {
    {0x84000000, 0x860cef18, 0x80100000},  // data
    {0x8d4d0380, 0x8d6036b0, 0x8229c000},  // code
};
enum Layout { unknown_layout, standard_layout, full_memory_layout };

inline u32 place(u32 address, Layout layout) {
    if (layout == full_memory_layout)
        for (const Move& move : moves)
            if (address >= move.from && address < move.end) return address - move.from + move.to;
    return address;
}

// Two words of stock's tables in L2, which no build moves, name one address in each moved range: a start-up
// function and an object. They tell the layout, or that it is none the dev mod knows.
const u32 marked_code = 0x8d4d20dc, marked_data = 0x840c59bc;
struct Marks { const volatile u32 *code, *data; };
inline Layout layout_at(const Marks& marks) {
    const Layout known[] = {standard_layout, full_memory_layout};
    for (Layout layout : known)
        if (*marks.code == place(marked_code, layout) && *marks.data == place(marked_data, layout)) return layout;
    return unknown_layout;
}
}}}
