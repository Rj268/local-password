// Throwaway probe: the Mac app's own transfer library inside a GTK app.
#import <AppKit/AppKit.h>
#include <gtk/gtk.h>
#include <dlfcn.h>
static void say(const char *t) { FILE *f = fopen("/tmp/probe-real.log", "a"); fprintf(f, "%s\n", t); fclose(f); }
static void token(const char *t) { char b[200]; snprintf(b, 200, "TOKEN %s", t ? t : "(none)"); say(b); }
static void quitting(void) { say("QUIT asked"); }
static gboolean end(gpointer x) { say("end (never asked to quit)"); gtk_main_quit(); return FALSE; }
int main(int c, char **v) {
  gtk_init(&c, &v);
  GtkWidget *w = gtk_window_new(GTK_WINDOW_TOPLEVEL); gtk_widget_show_all(w);
  NSString *p = [NSBundle.mainBundle.bundlePath stringByAppendingString:@"/Contents/PlugIns/LocalPasswordTransfer.bundle/Contents/MacOS/LocalPasswordTransfer"];
  void *l = dlopen(p.UTF8String, RTLD_NOW); if (!l) { say(dlerror()); return 1; }
  bool (*listen)(void *, void *) = dlsym(l, "lp_transfer_listen");
  say(listen(token, quitting) ? "listening" : "NOT listening");
  g_timeout_add(40000, end, NULL); gtk_main(); return 0; }
