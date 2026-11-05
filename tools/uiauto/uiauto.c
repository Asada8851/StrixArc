// uiauto: the few input events ws_perf needs to repeat what the user does by hand (open a Launchpad folder, close it),
// through CoreGraphics. Posting events needs the Accessibility / "control your computer" permission for the app the
// script runs in (Terminal): `uiauto check` asks for it once (macOS shows its prompt) and says whether it is granted.
//   uiauto check            0 when events can be posted, 1 (and macOS's prompt) when not
//   uiauto pos              the mouse position: "x y" (no permission needed)
//   uiauto click X Y        a left click at X,Y (screen points)
//   uiauto key CODE [cmd]   a key press by virtual key code (53 Escape, 36 Return), with Command when asked
//   uiauto drag X Y RX RY S a left-button drag from X,Y: a figure of eight RX wide and RY high, one loop every 2 s, for
//                           S seconds, the same path every time; it ends at X+40,Y+30, so that the caller can tell it moved
#include <ApplicationServices/ApplicationServices.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

static void post(CGEventRef e) { if (e) { CGEventPost(kCGHIDEventTap, e); CFRelease(e); } }
static void dragged(double x, double y) { post(CGEventCreateMouseEvent(NULL, kCGEventLeftMouseDragged, CGPointMake(x, y), kCGMouseButtonLeft)); }

int main(int argc, char **argv)
{
    if (argc < 2) { fprintf(stderr, "usage: uiauto check | pos | click X Y | key CODE [cmd] | drag X Y RX RY S\n"); return 2; }
    if (!strcmp(argv[1], "check")) {
        if (CGPreflightPostEventAccess()) { printf("uiauto: events allowed\n"); return 0; }
        CGRequestPostEventAccess();
        printf("uiauto: NOT allowed - System Settings > Privacy & Security > Accessibility: turn on the app this runs in\n");
        return 1;
    }
    if (!strcmp(argv[1], "pos")) {
        CGEventRef e = CGEventCreate(NULL);
        CGPoint p = CGEventGetLocation(e);
        if (e) CFRelease(e);
        printf("%.0f %.0f\n", p.x, p.y);
        return 0;
    }
    if (!strcmp(argv[1], "click") && argc >= 4) {
        CGPoint p = CGPointMake(atof(argv[2]), atof(argv[3]));
        post(CGEventCreateMouseEvent(NULL, kCGEventMouseMoved, p, kCGMouseButtonLeft));
        usleep(80000);
        post(CGEventCreateMouseEvent(NULL, kCGEventLeftMouseDown, p, kCGMouseButtonLeft));
        usleep(40000);
        post(CGEventCreateMouseEvent(NULL, kCGEventLeftMouseUp, p, kCGMouseButtonLeft));
        return 0;
    }
    if (!strcmp(argv[1], "key") && argc >= 3) {
        const CGKeyCode k = (CGKeyCode)atoi(argv[2]);
        const CGEventFlags f = (argc >= 4 && !strcmp(argv[3], "cmd")) ? kCGEventFlagMaskCommand : 0;
        CGEventRef d = CGEventCreateKeyboardEvent(NULL, k, true), u = CGEventCreateKeyboardEvent(NULL, k, false);
        if (d) CGEventSetFlags(d, f);
        if (u) CGEventSetFlags(u, f);
        post(d); usleep(30000); post(u);
        return 0;
    }
    if (!strcmp(argv[1], "drag") && argc >= 7) {
        const double x = atof(argv[2]), y = atof(argv[3]), rx = atof(argv[4]), ry = atof(argv[5]), secs = atof(argv[6]);
        const CGPoint p = CGPointMake(x, y), end = CGPointMake(x + 40, y + 30);
        post(CGEventCreateMouseEvent(NULL, kCGEventMouseMoved, p, kCGMouseButtonLeft));
        usleep(100000);
        post(CGEventCreateMouseEvent(NULL, kCGEventLeftMouseDown, p, kCGMouseButtonLeft));
        usleep(150000);
        const uint64_t t0 = clock_gettime_nsec_np(CLOCK_UPTIME_RAW);
        double px = x, py = y;
        for (;;) {   // by the clock: late events skip ahead on the path instead of slowing it
            const double t = (double)(clock_gettime_nsec_np(CLOCK_UPTIME_RAW) - t0) / 1e9;
            if (t >= secs) break;
            px = x + rx * sin(M_PI * t); py = y + ry * sin(2 * M_PI * t);
            dragged(px, py);
            usleep(4000);
        }
        for (int i = 1; i <= 20; i++) { dragged(px + (end.x - px) * i / 20, py + (end.y - py) * i / 20); usleep(4000); }
        usleep(100000);
        post(CGEventCreateMouseEvent(NULL, kCGEventLeftMouseUp, end, kCGMouseButtonLeft));
        return 0;
    }
    fprintf(stderr, "uiauto: unknown command %s\n", argv[1]);
    return 2;
}
