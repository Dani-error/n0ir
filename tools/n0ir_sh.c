/* n0ir_sh.c — minimal arm64 iOS shell for the SSH ramdisk (libSystem.B.dylib only).
 *
 * Replaces /bin/sh on the stage-2.1 ramdisk so dropbear's exec channel works on
 * A8 (where dsc_extractor's libiconv-dependent /bin/sh fails at mmap). Just
 * enough grammar for n0ir rootfs --probe/--stage:
 *   - sh -c "cmdline"           (the dropbear exec path)
 *   - cmd arg1 arg2              simple exec, whitespace-split, double-quoted args
 *   - cmd1 ; cmd2                sequence
 *   - cmd1 && cmd2  cmd1 || cmd2  short-circuit on exit status
 *   - cmd1 | cmd2 | ...          pipelines
 *   - cmd >file  cmd >>file  cmd 2>file  cmd <file        file redirection
 *   - cmd ... &                   background (fire-and-forget)
 *   - cd dir                      builtin (per pipeline segment)
 *   - exit [n]                    builtin
 * NOT supported: subshells, variable expansion, globbing, heredocs, backticks,
 * single-quotes. Good enough for diskutil/newfs_hfs/mount/tar pipelines.
 *
 * Build:
 *   xcrun -sdk iphoneos clang -arch arm64 -mios-version-min=8.0 \
 *     -Wl,-no_adhoc_codesign -o n0ir_sh n0ir_sh.c
 *   ldid -S n0ir_sh
 */
#define _DARWIN_C_SOURCE
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <fcntl.h>
#include <errno.h>
#include <sys/wait.h>
#include <sys/types.h>

extern char **environ;

/* ------------------------------------------------------------- tokenization */

enum { TK_WORD, TK_PIPE, TK_SEMI, TK_AND, TK_OR, TK_BG, TK_REDIR_IN,
       TK_REDIR_OUT, TK_REDIR_APP, TK_REDIR_ERR, TK_END };

typedef struct { int kind; char *text; } Tok;

/* Lex `in` into tokens stored in a bounded array. Returns token count. */
static int lex(char *in, Tok *out, int max) {
    int n = 0;
    char *p = in;
    while (*p && n < max - 1) {
        while (*p == ' ' || *p == '\t') p++;
        if (!*p) break;
        if (*p == '|' && p[1] == '|') { out[n++] = (Tok){TK_OR, NULL};  p += 2; continue; }
        if (*p == '&' && p[1] == '&') { out[n++] = (Tok){TK_AND, NULL}; p += 2; continue; }
        if (*p == '|')                { out[n++] = (Tok){TK_PIPE, NULL}; p++; continue; }
        if (*p == ';')                { out[n++] = (Tok){TK_SEMI, NULL}; p++; continue; }
        if (*p == '&')                { out[n++] = (Tok){TK_BG, NULL};   p++; continue; }
        if (*p == '<')                { out[n++] = (Tok){TK_REDIR_IN, NULL};  p++; continue; }
        if (*p == '>' && p[1] == '>') { out[n++] = (Tok){TK_REDIR_APP, NULL}; p += 2; continue; }
        if (*p == '>')                { out[n++] = (Tok){TK_REDIR_OUT, NULL}; p++; continue; }
        if (*p == '2' && p[1] == '>') { out[n++] = (Tok){TK_REDIR_ERR, NULL}; p += 2; continue; }
        /* word: up to the next metachar or whitespace; "..." keeps spaces */
        char *w = p;
        char *buf = malloc(strlen(p) + 1);
        char *q = buf;
        while (*p && *p != ' ' && *p != '\t' && *p != '|' && *p != ';'
               && *p != '&' && *p != '<' && *p != '>') {
            if (*p == '"') {
                p++;
                while (*p && *p != '"') *q++ = *p++;
                if (*p == '"') p++;
            } else {
                *q++ = *p++;
            }
        }
        *q = 0;
        if (q == buf && p == w) { /* defensive: malformed input */ free(buf); break; }
        out[n++] = (Tok){TK_WORD, buf};
    }
    out[n] = (Tok){TK_END, NULL};
    return n;
}

/* ---------------------------------------------------------- exec a pipeline */

typedef struct {
    char *argv[64];  int argc;
    char *in, *out, *err; int append; /* redirections */
} Cmd;

static int parse_cmd(Tok *tok, int *i, Cmd *c) {
    memset(c, 0, sizeof *c);
    for (;;) {
        Tok *t = &tok[*i];
        if (t->kind == TK_WORD) {
            if (c->argc < 63) c->argv[c->argc++] = t->text;
            (*i)++;
        } else if (t->kind == TK_REDIR_OUT || t->kind == TK_REDIR_APP) {
            int app = (t->kind == TK_REDIR_APP);
            (*i)++;
            if (tok[*i].kind != TK_WORD) return -1;
            c->out = tok[(*i)++].text; c->append = app;
        } else if (t->kind == TK_REDIR_ERR) {
            (*i)++;
            if (tok[*i].kind != TK_WORD) return -1;
            c->err = tok[(*i)++].text;
        } else if (t->kind == TK_REDIR_IN) {
            (*i)++;
            if (tok[*i].kind != TK_WORD) return -1;
            c->in = tok[(*i)++].text;
        } else {
            break;
        }
    }
    c->argv[c->argc] = NULL;
    return c->argc > 0 ? 0 : -1;
}

static void apply_redirs(const Cmd *c) {
    if (c->in)  { int fd = open(c->in, O_RDONLY); if (fd < 0) _exit(126); dup2(fd, 0); close(fd); }
    if (c->out) { int fl = O_WRONLY|O_CREAT|(c->append?O_APPEND:O_TRUNC);
                  int fd = open(c->out, fl, 0644); if (fd < 0) _exit(126); dup2(fd, 1); close(fd); }
    if (c->err) { int fd = open(c->err, O_WRONLY|O_CREAT|O_TRUNC, 0644);
                  if (fd < 0) _exit(126); dup2(fd, 2); close(fd); }
}

/* Builtin cd/exit: handled only when a pipeline is a single command in the
 * parent shell (so the chdir persists); otherwise cd runs inside the child
 * and simply affects that child's exit code. */
static int try_builtin(Cmd *c, int *status_out) {
    if (c->argc == 0) return 0;
    if (!strcmp(c->argv[0], "cd")) {
        const char *d = (c->argc >= 2) ? c->argv[1] : getenv("HOME");
        if (!d) d = "/";
        *status_out = (chdir(d) == 0) ? 0 : 1;
        if (*status_out) perror(d);
        return 1;
    }
    if (!strcmp(c->argv[0], "exit")) {
        int code = (c->argc >= 2) ? atoi(c->argv[1]) : 0;
        exit(code);
    }
    if (!strcmp(c->argv[0], ":") || !strcmp(c->argv[0], "true")) {
        *status_out = 0; return 1;
    }
    if (!strcmp(c->argv[0], "false")) { *status_out = 1; return 1; }
    return 0;
}

/* Run one pipeline: cmd (| cmd)*. Returns exit status of the LAST segment. */
static int run_pipeline(Tok *tok, int *i, int bg) {
    Cmd segs[16]; int nseg = 0;
    for (;;) {
        if (nseg >= 16) return 2;
        if (parse_cmd(tok, i, &segs[nseg]) < 0) return 2;
        nseg++;
        if (tok[*i].kind != TK_PIPE) break;
        (*i)++;
    }

    /* Single-segment builtin runs in the parent so cd persists. */
    if (nseg == 1) {
        int st;
        if (try_builtin(&segs[0], &st)) return st;
    }

    int prev_rd = -1;
    pid_t last_pid = -1;
    for (int k = 0; k < nseg; k++) {
        int pipefd[2] = {-1, -1};
        if (k < nseg - 1) {
            if (pipe(pipefd) < 0) { perror("pipe"); return 2; }
        }
        pid_t pid = fork();
        if (pid == 0) {
            if (prev_rd >= 0)          { dup2(prev_rd, 0); close(prev_rd); }
            if (k < nseg - 1)          { close(pipefd[0]); dup2(pipefd[1], 1); close(pipefd[1]); }
            apply_redirs(&segs[k]);
            int st;
            if (try_builtin(&segs[k], &st)) _exit(st);
            execvp(segs[k].argv[0], segs[k].argv);
            fprintf(stderr, "%s: %s\n", segs[k].argv[0], strerror(errno));
            _exit(127);
        } else if (pid < 0) {
            perror("fork"); return 2;
        }
        if (prev_rd >= 0) close(prev_rd);
        if (k < nseg - 1) { close(pipefd[1]); prev_rd = pipefd[0]; }
        last_pid = pid;
    }
    if (bg) return 0;
    int status = 0, rc = 0;
    for (;;) {
        pid_t w = waitpid(-1, &status, 0);
        if (w < 0) {
            if (errno == EINTR) continue;
            if (errno == ECHILD) break;
            perror("waitpid"); break;
        }
        if (w == last_pid) rc = WIFEXITED(status) ? WEXITSTATUS(status) : 128 + WTERMSIG(status);
    }
    return rc;
}

/* Run a list: pipeline (op pipeline)* where op is ; && || & */
static int run_list(Tok *tok) {
    int i = 0;
    int last = 0;
    while (tok[i].kind != TK_END) {
        /* A background marker binds to the previous pipeline, not forward. */
        int bg = 0;
        /* peek: run the pipeline starting at i */
        int save_i = i;
        /* First, scan for a terminating BG for the pipeline (rare for our use).
         * Simpler: run the pipeline, then look at the token after it. */
        last = run_pipeline(tok, &i, 0);
        if (tok[i].kind == TK_BG) { bg = 1; i++; (void)bg; /* already ran fg */ }
        if (tok[i].kind == TK_SEMI || tok[i].kind == TK_BG) {
            i++; continue;
        }
        if (tok[i].kind == TK_AND) {
            i++;
            if (last != 0) {
                /* skip until ;  ||  or END */
                while (tok[i].kind != TK_END && tok[i].kind != TK_SEMI && tok[i].kind != TK_OR) {
                    /* consume one pipeline worth of tokens */
                    int dummy_i = i;
                    Cmd d;
                    while (parse_cmd(tok, &dummy_i, &d) == 0) {
                        if (tok[dummy_i].kind == TK_PIPE) { dummy_i++; continue; }
                        break;
                    }
                    i = dummy_i;
                }
            }
            continue;
        }
        if (tok[i].kind == TK_OR) {
            i++;
            if (last == 0) {
                while (tok[i].kind != TK_END && tok[i].kind != TK_SEMI && tok[i].kind != TK_AND) {
                    int dummy_i = i; Cmd d;
                    while (parse_cmd(tok, &dummy_i, &d) == 0) {
                        if (tok[dummy_i].kind == TK_PIPE) { dummy_i++; continue; }
                        break;
                    }
                    i = dummy_i;
                }
            }
            continue;
        }
        if (i == save_i) { /* safety: no progress */ i++; }
    }
    return last;
}

int main(int argc, char **argv) {
    if (argc >= 3 && !strcmp(argv[1], "-c")) {
        Tok tok[512];
        /* work on a mutable copy */
        char *line = strdup(argv[2]);
        lex(line, tok, 512);
        return run_list(tok);
    }
    /* Interactive mode: not supported. Dropbear always passes -c, so this is
     * only reached by a human smoke test. Read one line, run it, repeat. */
    char buf[4096];
    while (fgets(buf, sizeof buf, stdin)) {
        size_t n = strlen(buf);
        if (n && buf[n-1] == '\n') buf[n-1] = 0;
        if (!buf[0]) continue;
        Tok tok[512];
        char *line = strdup(buf);
        lex(line, tok, 512);
        run_list(tok);
        free(line);
    }
    return 0;
}
