// Dev mod: the device side of opxy-dev (README.md). It answers the computer's requests over USB MIDI.
#include <opxy/extension.hpp>
#include "screen.hpp"

namespace opxy { namespace extensions { namespace opxy_dev {
namespace {
u8 answer[host_reply_bytes];

void host_message(const HostMessage& message, const HostServices& services) {
    if (message.type != screen_type) return;
    const u32 bytes = screen_answer(services.screen(), message.payload, message.bytes, answer);
    if (bytes) services.reply(screen_type, answer, bytes);
}
}
extern constexpr Hooks hooks = Hooks().with_host_message(host_message);
}}}
