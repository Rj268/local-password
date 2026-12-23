// Throwaway probe: the Mac app's own transfer library inside a GTK app.
#import <AppKit/AppKit.h>
#ifndef NO_GTK
#include <gtk/gtk.h>
#endif
#include <dlfcn.h>
static void say(const char *t) { FILE *f = fopen("/tmp/probe-real.log", "a"); fprintf(f, "%s\n", t); fclose(f); }
static void token(const char *t) { char b[200]; snprintf(b, 200, "TOKEN %s", t ? t : "(none)"); say(b); }
static void quitting(void) { say("QUIT asked"); }
#ifndef NO_GTK
static gboolean end(gpointer x) { say("end (never asked to quit)"); gtk_main_quit(); return FALSE; }
#endif
int main(int c, char **v) {
#ifdef NO_GTK
  [NSApplication sharedApplication];  // As GDK starts and pumps events: no run, no finishLaunching.
  NSWindow *w = [[NSWindow alloc] initWithContentRect:NSMakeRect(0, 0, 300, 200) styleMask:NSWindowStyleMaskTitled backing:NSBackingStoreBuffered defer:NO];
  [w makeKeyAndOrderFront:nil];
#else
  gtk_init(&c, &v);
  GtkWidget *w = gtk_window_new(GTK_WINDOW_TOPLEVEL); gtk_widget_show_all(w);
#endif
  NSString *p = [NSBundle.mainBundle.bundlePath stringByAppendingString:@"/Contents/PlugIns/LocalPasswordTransfer.bundle/Contents/MacOS/LocalPasswordTransfer"];
  void *l = dlopen(p.UTF8String, RTLD_NOW); if (!l) { say(dlerror()); return 1; }
  bool (*listen)(void *, void *) = dlsym(l, "lp_transfer_listen");
  say(listen(token, quitting) ? "listening" : "NOT listening");
#ifdef NO_GTK
  NSDate *stop = [NSDate dateWithTimeIntervalSinceNow:40];
  while (stop.timeIntervalSinceNow > 0) @autoreleasepool {
    NSEvent *e = [NSApp nextEventMatchingMask:NSEventMaskAny untilDate:[NSDate dateWithTimeIntervalSinceNow:0.2] inMode:NSDefaultRunLoopMode dequeue:YES];
    if (e) [NSApp sendEvent:e]; }
  say("end (never asked to quit)");
#else
  g_timeout_add(40000, end, NULL); gtk_main();
#endif
  return 0; }
