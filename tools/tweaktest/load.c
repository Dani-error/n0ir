extern void *dlopen(const char *, int), *dlsym(void *, const char *); extern const char *dlerror(void);
int main(int c, char **v) { int (*say)(const char *, ...) = dlsym((void *)-2, "printf"); int (*fl)(void *) = dlsym((void *)-2, "fflush");
  for (int i = 1; i < c; i++) { void *h = dlopen(v[i], 2); say("%s: %s\n", v[i], h ? "ok" : dlerror()); fl(0); } return 0; }
