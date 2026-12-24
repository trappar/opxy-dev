// Finding the stock OS: standard and full memory, and no answer but the screenshot anywhere else.
#include "extension.cpp"

#define CHECK(value) do { if (!(value)) return __LINE__; } while (false)
using namespace opxy;
using namespace opxy::extensions;

namespace {
u32 replies;
bool fake_reply(u32, const void*, u32) { ++replies; return true; }
const u16 pixels[4] = {};
Screen small_screen() { return {pixels, 2, 2, 2}; }
const HostServices services = {fake_reply, small_screen};
// Malformed for every type but the screenshot's, so nothing in stock is touched.
bool ask(u32 type, u32 bytes) {
    const u8 request[4] = {};
    const u32 before = replies;
    opxy_dev::hooks.host_message({type, request, bytes}, services);
    return replies != before;
}
template <class T> bool is(T* pointer, u32 address) {
    return reinterpret_cast<__UINTPTR_TYPE__>(pointer) == address;
}
}

int main() {
    using namespace opxy_dev;
    CHECK(is(marks.code, 0x08002138) && is(marks.data, 0x080024c4));
    u32 code = 0, data = 0;
    marks = {&code, &data};
    // Unknown, or only one of the two where a layout has it: the screenshot alone is answered, stock stays unset.
    const u32 wrong[][2] = {{0, 0}, {0x8d4d20dc, 0x801c59bc}, {0x8229dd5c, 0x840c59bc}, {0x8229dd60, 0x801c59bc}};
    for (const auto& pair : wrong) {
        code = pair[0];
        data = pair[1];
        CHECK(!ask(state_type, 0) && !ask(remote_type, 0) && !ask(pattern_type, 0) && ask(screen_type, 4));
        CHECK(layout == unknown_layout && !stock.midi && !stock.select_pattern);
    }
    // Stock's own layout.
    code = 0x8d4d20dc;
    data = 0x840c59bc;
    ask(state_type, 0);
    CHECK(layout == standard_layout && is(stock.midi, 0x840706cc) && is(stock.select_pattern, 0x8d585c34));
    CHECK(is(stock.shift, 0x0803be9c));
    // Full memory: both shifts, and L2 where it was.
    layout = unknown_layout;
    code = 0x8229dd5c;
    data = 0x801c59bc;
    ask(state_type, 0);
    CHECK(layout == full_memory_layout && is(stock.midi, 0x801706cc) && is(stock.select_pattern, 0x823518b4));
    CHECK(is(stock.shift, 0x0803be9c));
    // An address the OS stored is used as it is, even inside a moved range.
    CHECK(is(stock.at(0x84a01234), 0x84a01234));
    return 0;
}
