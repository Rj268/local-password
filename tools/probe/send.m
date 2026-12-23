// Throwaway probe: hand a user activity to an app the way the system does (private calls, only here).
#import <AppKit/AppKit.h>
#import <objc/runtime.h>
#import <objc/message.h>
static void dump(const char *n, NSArray *words) {
  Class k = objc_getClass(n); if (!k) { printf("no class %s\n", n); return; }
  for (int m = 0; m < 2; m++) { unsigned c; Method *l = class_copyMethodList(m ? object_getClass(k) : k, &c);
    for (unsigned i = 0; i < c; i++) { NSString *s = NSStringFromSelector(method_getName(l[i]));
      for (NSString *w in words) if ([s containsString:w]) { printf("%s[%s %s] %s\n", m ? "+" : "-", n, s.UTF8String, method_getTypeEncoding(l[i])); break; } } }
}
int main(int c, char **v) { @autoreleasepool {
  if (c < 2) {
    dump("LSApplicationWorkspace", @[@"serActivity"]); dump("NSWorkspace", @[@"serActivity"]);
    dump("NSApplication", @[@"serActivity", @"AppleEvent", @"_handleAE", @"CoreEvent"]); dump("_LSOpenConfiguration", @[@"init", @"ctivate"]);
    dump("LSApplicationRecord", @[@"initWith"]); return 0; }
  NSUserActivity *a = [[NSUserActivity alloc] initWithActivityType:@"ASCredentialExchangeActivity"];
  a.title = @"probe"; a.userInfo = @{@"ASCredentialImportToken": [NSUUID UUID]};
  NSURL *u = [NSURL fileURLWithPath:@(v[1])]; NSError *e = nil;
  id rec = ((id (*)(id, SEL, id, BOOL, NSError **))objc_msgSend)([objc_getClass("LSApplicationRecord") alloc], sel_registerName("initWithURL:allowPlaceholder:error:"), u, NO, &e);
  printf("record %s %s\n", [rec description].UTF8String, e.description.UTF8String);
  id ws = ((id (*)(id, SEL))objc_msgSend)(objc_getClass("LSApplicationWorkspace"), sel_registerName("defaultWorkspace"));
  SEL s = sel_registerName("openUserActivity:usingApplicationRecord:configuration:completionHandler:");
  if (![ws respondsToSelector:s]) { printf("no openUserActivity\n"); return 1; }
  id cfg = [objc_getClass("_LSOpenConfiguration") new]; __block BOOL done = NO;
  ((void (*)(id, SEL, id, id, id, id))objc_msgSend)(ws, s, a, rec, cfg, ^(id r, NSError *err) { printf("opened: %s error: %s\n", [r description].UTF8String, err.description.UTF8String); done = YES; });
  for (int i = 0; i < 80 && !done; i++) [NSRunLoop.currentRunLoop runUntilDate:[NSDate dateWithTimeIntervalSinceNow:0.1]];
  printf("done=%d\n", done); } return 0; }
