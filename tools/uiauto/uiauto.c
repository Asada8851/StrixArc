// uiauto: the few input events ws_perf needs to repeat what the user does by hand (open a Launchpad folder, close it),
// through CoreGraphics. Posting events needs the Accessibility / "control your computer" permission for the app the
// script runs in (Terminal): `uiauto check` asks for it once (macOS shows its prompt) and says whether it is granted.
//   uiauto check            0 when events can be posted, 1 (and macOS's prompt) when not
//   uiauto pos              the mouse position: "x y" (no permission needed)
//   uiauto click X Y        a left click at X,Y (screen points)
//   uiauto key CODE [cmd]   a key press by virtual key code (53 Escape, 36 Return), with Command when asked
#include <ApplicationServices/ApplicationServices.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

static void post(CGEventRef e) { if (e) { CGEventPost(kCGHIDEventTap, e); CFRelease(e); } }

int main(int argc, char **argv)
{
    if (argc < 2) { fprintf(stderr, "usage: uiauto check | pos | click X Y | key CODE [cmd]\n"); return 2; }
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
    fprintf(stderr, "uiauto: unknown command %s\n", argv[1]);
    return 2;
}
