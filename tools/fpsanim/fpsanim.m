// fpsanim [seconds] [timer|vsync [ms]]: a window with a square CoreAnimation moves at every step (no implicit animations), so
// WindowServer has a new frame to composite at every refresh. fps_check.sh and ws_perf.sh count the frames WindowServer
// presents meanwhile (debug.nvaccel_iop_ok); this prints how many moves the app made, how evenly, and the refresh AppKit
// reports.
//   timer (the default, as before): an NSTimer every 1/120 s, whatever the panel's rate. It runs on the clock and the
//          period of PhxAMDFB's VBL tick, so where its moves fall within WindowServer's frame is one random offset for
//          the whole run: near WindowServer's cut-off some frames get no move and some get two (round 91: one pass in
//          24 at 97 fps, and stretches of the minute-long one).
//   vsync: the view's display link (macOS 14+), the way an app that animates by hand is paced: one move per refresh the
//          system announces. What this mode loses is the driver's; what only the timer mode loses is the timer's.
//          With [ms] each move is made that long after its callback (the main thread waits): round 93-94 found these
//          moves composited every other tick whatever the driver did with its tick, so where in the refresh a move must
//          arrive for WindowServer to take every one is looked for from this side. Also printed: how long after the
//          vsync it stands for the callback runs, how long before the one it aims at, and the link's own period.
// Build: clang -fobjc-arc -framework Cocoa -framework QuartzCore -o fpsanim fpsanim.m
#import <Cocoa/Cocoa.h>
#import <QuartzCore/QuartzCore.h>
#import <mach/mach_time.h>

@interface Mover : NSObject
@property CALayer *sq;
@property double secs;
@property unsigned long moves, late;   // late: steps more than 1.5 intervals after the one before
@property double first, last, maxGap;
@property double delay;                       // vsync mode: seconds between the callback and its move
@property double sumAfter, sumBefore, sumPeriod;   // vsync mode: callback after its vsync, before its target, link period
@property unsigned long links;
- (void)step:(id)sender;
@end

@implementation Mover
- (void)step:(id)sender {
    if (@available(macOS 14.0, *)) {
        if ([sender isKindOfClass:[CADisplayLink class]]) {
            CADisplayLink *dl = sender;
            const double at = CACurrentMediaTime();
            self.sumAfter += at - dl.timestamp;
            self.sumBefore += dl.targetTimestamp - at;
            self.sumPeriod += dl.targetTimestamp - dl.timestamp;
            self.links++;
            if (self.delay > 0) {
                mach_timebase_info_data_t tb;
                mach_timebase_info(&tb);
                mach_wait_until(mach_absolute_time() + (uint64_t)(self.delay * 1e9 * tb.denom / tb.numer));
            }
        }
    }
    const double now = CACurrentMediaTime();
    if (!self.moves) self.first = now;
    else {
        const double gap = now - self.last;
        if (gap > self.maxGap) self.maxGap = gap;
        if (gap > 1.5 / 120) self.late++;
    }
    self.last = now;
    self.moves++;
    const double ph = now - self.first;
    [CATransaction begin];
    [CATransaction setDisableActions:YES];
    self.sq.position = CGPointMake(70 + fmod(ph * 480.0, 580.0), 210 + 120 * sin(ph * 6.0));
    [CATransaction commit];
    if (ph >= self.secs) {
        if ([sender respondsToSelector:@selector(invalidate)]) [sender invalidate];
        [NSApp stop:nil];
        [NSApp postEvent:[NSEvent otherEventWithType:NSEventTypeApplicationDefined location:NSZeroPoint modifierFlags:0
                                           timestamp:0 windowNumber:0 context:nil subtype:0 data1:0 data2:0] atStart:NO];
    }
}
@end

int main(int argc, char **argv) {
    @autoreleasepool {
        const double secs = argc > 1 ? atof(argv[1]) : 8.0;
        BOOL vsync = argc > 2 && !strcmp(argv[2], "vsync");
        if (argc > 2 && !vsync && strcmp(argv[2], "timer")) { fprintf(stderr, "usage: fpsanim [seconds] [timer|vsync [ms]]\n"); return 2; }
        const double delayMs = vsync && argc > 3 ? atof(argv[3]) : 0;
        if (delayMs < 0 || delayMs > 8) { fprintf(stderr, "fpsanim: the delay is 0..8 ms\n"); return 2; }
        [NSApplication sharedApplication];
        [NSApp setActivationPolicy:NSApplicationActivationPolicyAccessory];
        NSWindow *w = [[NSWindow alloc] initWithContentRect:NSMakeRect(160, 160, 720, 420) styleMask:NSWindowStyleMaskTitled
                                                    backing:NSBackingStoreBuffered defer:NO];
        w.title = @"nullarc fpsanim";
        w.level = NSFloatingWindowLevel;
        NSView *v = w.contentView;
        v.wantsLayer = YES;
        v.layer.backgroundColor = CGColorCreateGenericRGB(0.08, 0.08, 0.12, 1);
        CALayer *sq = [CALayer layer];
        sq.bounds = CGRectMake(0, 0, 120, 120);
        sq.backgroundColor = CGColorCreateGenericRGB(1, 0.55, 0, 1);
        [v.layer addSublayer:sq];
        [w makeKeyAndOrderFront:nil];
        [NSApp activateIgnoringOtherApps:YES];
        Mover *m = [Mover new];
        m.sq = sq;
        m.secs = secs;
        m.delay = delayMs / 1000;
        const char *mode = "timer";
        if (vsync) {
            if (@available(macOS 14.0, *)) {
                CADisplayLink *dl = [v displayLinkWithTarget:m selector:@selector(step:)];
                [dl addToRunLoop:[NSRunLoop currentRunLoop] forMode:NSRunLoopCommonModes];
                mode = "vsync";
            } else {
                fprintf(stderr, "fpsanim: no display link before macOS 14, using the timer\n");
                vsync = NO;
            }
        }
        if (!vsync) {
            NSTimer *t = [NSTimer timerWithTimeInterval:1.0 / 120 target:m selector:@selector(step:) userInfo:nil repeats:YES];
            [[NSRunLoop currentRunLoop] addTimer:t forMode:NSRunLoopCommonModes];
        }
        [NSApp run];
        const double el = m.moves ? m.last - m.first : 0;
        long maxfps = 0;
        if (@available(macOS 12.0, *)) maxfps = (long)NSScreen.mainScreen.maximumFramesPerSecond;
        char link[160] = "";
        if (m.links)
            snprintf(link, sizeof link, " +%.1f ms; link: callback %.2f ms after its vsync, %.2f ms before its target, period %.3f ms",
                     delayMs, m.sumAfter / m.links * 1000, m.sumBefore / m.links * 1000, m.sumPeriod / m.links * 1000);
        printf("fpsanim: %lu moves in %.1f s (%.1f/s) by %s%s, %lu late, longest gap %.1f ms; AppKit says the screen runs at %ld fps\n",
               m.moves, el, el > 0 ? (m.moves - 1) / el : 0.0, mode, link, m.late, m.maxGap * 1000, maxfps);
    }
    return 0;
}
