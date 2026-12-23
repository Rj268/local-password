// Throwaway probe: a GTK app like ours. Logs which system hand-overs reach the delegate.
#import <AppKit/AppKit.h>
#import <Carbon/Carbon.h>
#include <gtk/gtk.h>
static NSString *logPath;
static void say(NSString *t) {
  FILE *f = fopen(logPath.fileSystemRepresentation, "a"); fprintf(f, "%s\n", t.UTF8String); fclose(f);
}
@interface D : NSObject <NSApplicationDelegate> @end
@implementation D
- (void)applicationWillFinishLaunching:(NSNotification *)n { say(@"willFinishLaunching"); }
- (void)applicationDidFinishLaunching:(NSNotification *)n { say(@"didFinishLaunching"); }
- (void)application:(NSApplication *)a openURLs:(NSArray<NSURL *> *)u { say([NSString stringWithFormat:@"openURLs %@", u.firstObject.lastPathComponent]); }
- (BOOL)application:(NSApplication *)a willContinueUserActivityWithType:(NSString *)t { say([@"willContinue " stringByAppendingString:t]); return NO; }
- (BOOL)application:(NSApplication *)a continueUserActivity:(NSUserActivity *)u restorationHandler:(void (^)(NSArray *))h {
  say([NSString stringWithFormat:@"CONTINUE %@ %@", u.activityType, u.userInfo]);
  for (NSString *l in NSThread.callStackSymbols) say([@"    " stringByAppendingString:l]);
  return YES; }
- (void)application:(NSApplication *)a didFailToContinueUserActivityWithType:(NSString *)t error:(NSError *)e { say([NSString stringWithFormat:@"didFail %@ %@", t, e]); }
- (NSApplicationTerminateReply)applicationShouldTerminate:(NSApplication *)a { say(@"shouldTerminate"); return NSTerminateNow; }
@end
static void handlers(NSString *when) {
  AEEventHandlerUPP h; SRefCon r; NSMutableString *s = [NSMutableString string];
  struct { OSType c, i; const char *n; } e[] = {{'aevt','oapp',"oapp"},{'aevt','rapp',"rapp"},{'aevt','odoc',"odoc"},{'aevt','quit',"quit"},{'GURL','GURL',"GURL"},{typeWildCard,typeWildCard,"any"}};
  for (int k = 0; k < 6; k++) [s appendFormat:@" %s=%d", e[k].n, (int)AEGetEventHandler(e[k].c, e[k].i, &h, &r, false)];
  say([NSString stringWithFormat:@"handlers %@:%@", when, s]);
}
static gboolean quit(gpointer x) { handlers(@"at end"); say(@"end"); gtk_main_quit(); return FALSE; }
static gboolean tick(gpointer x) { handlers(@"in loop"); say([NSString stringWithFormat:@"finishedLaunching=%d mainMenu=%@", NSRunningApplication.currentApplication.finishedLaunching, NSApp.mainMenu ? @"yes" : @"no"]); return FALSE; }
int main(int c, char **v) {
  NSString *name = NSBundle.mainBundle.infoDictionary[@"CFBundleName"];
  logPath = [@"/tmp/probe-" stringByAppendingFormat:@"%@.log", name];
  BOOL finish = [name isEqual:@"ProbeFinish"], late = [name isEqual:@"ProbeLate"];
  gtk_init(&c, &v);
  static D *d; d = [D new];
  if (finish) { NSApp.delegate = d; @try { [NSApp finishLaunching]; say(@"finishLaunching called early"); } @catch (NSException *e) { say([@"EXCEPTION " stringByAppendingString:e.description]); } }
  GtkWidget *w = gtk_window_new(GTK_WINDOW_TOPLEVEL); gtk_window_set_title(GTK_WINDOW(w), name.UTF8String);
  gtk_widget_show_all(w);
  if (!finish) NSApp.delegate = d;
  if (late) { @try { [NSApp finishLaunching]; say(@"finishLaunching called after the window"); } @catch (NSException *e) { say([@"EXCEPTION " stringByAppendingString:e.description]); } }
  handlers(@"before loop");
  g_timeout_add(2500, tick, NULL); g_timeout_add(25000, quit, NULL);
  gtk_main(); return 0;
}
