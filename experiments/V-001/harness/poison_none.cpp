// Timing binary (v001_harness): no poisoned allocation (ADR-0003 section 3.3,
// revised after the owner's PR #4 review, item 4). The global allocation
// functions are the C++ library's own; this file only tells the driver that
// --poison is unavailable.
namespace v001 {
bool poison_supported() { return false; }
void set_poison(bool) {}
}  // namespace v001
