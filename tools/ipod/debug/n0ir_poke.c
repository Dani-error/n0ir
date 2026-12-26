extern int open(const char*,int,...);
extern long long lseek(int,long long,int);
extern long read(int,void*,unsigned long);
extern long write(int,const void*,unsigned long);
extern int close(int);
extern unsigned long strlen(const char*);
extern int snprintf(char*,unsigned long,const char*,...);
extern void *dlsym(void*,const char*);
#define O_RDWR 2
static int hx(char c){ if(c>='0'&&c<='9')return c-'0'; if(c>='a'&&c<='f')return c-'a'+10; if(c>='A'&&c<='F')return c-'A'+10; return -1; }
static long long parsehex(const char*s){ long long v=0; if(s[0]=='0'&&(s[1]=='x'||s[1]=='X'))s+=2; for(;*s;s++){ int d=hx(*s); if(d<0)break; v=v*16+d; } return v; }
int main(int argc,char**argv){
  char msg[300];
  /* n0ir_poke -r <file> <hexoff:hexlen>... : print each span as one hex line, read-only */
  if(argc>=4 && argv[1][0]=='-' && argv[1][1]=='r'){
    int rf=open(argv[2],0); if(rf<0){ write(2,"open failed\n",12); return 1; }
    for(int a=3;a<argc;a++){
      const char*c=argv[a]; while(*c&&*c!=':')c++; if(!*c) return 2;
      long long o=parsehex(argv[a]), left=parsehex(c+1);
      if(lseek(rf,o,0)!=o){ write(2,"lseek failed\n",13); return 1; }
      while(left>0){ unsigned char d[64]; long n=read(rf,d,left>64?64:(unsigned long)left); if(n<=0) return 1;
        char h[128]; for(long i=0;i<n;i++){ h[2*i]="0123456789abcdef"[d[i]>>4]; h[2*i+1]="0123456789abcdef"[d[i]&15]; }
        write(1,h,(unsigned long)n*2); left-=n; }
      write(1,"\n",1);
    }
    close(rf); return 0;
  }
  /* n0ir_poke -s : write everything to storage; a DFU reset right after an install lost file permissions */
  if(argc==2 && argv[1][0]=='-' && argv[1][1]=='s'){
    void (*sync)(void)=dlsym((void*)-2,"sync"); int (*fcntl)(int,int,...)=dlsym((void*)-2,"fcntl");
    int d=open("/usr/libexec",0); if(!sync||!fcntl||d<0) return 1;
    sync(); int r=fcntl(d,51 /* F_FULLFSYNC */); close(d); return r==-1; }
  if(argc<4){ write(2,"usage: n0ir_poke <file> <0xoffset> <hexbytes> [expect_hex]\n",57); return 2; }
  int fd=open(argv[1],O_RDWR); if(fd<0){ write(2,"open failed\n",12); return 1; }
  long long off=parsehex(argv[2]);
  const char*h=argv[3]; int n=(int)strlen(h)/2; if(n>64)n=64;
  unsigned char buf[64],orig[64];
  for(int i=0;i<n;i++) buf[i]=(unsigned char)((hx(h[2*i])<<4)|hx(h[2*i+1]));
  if(lseek(fd,off,0)!=off){ write(2,"lseek failed\n",13); close(fd); return 1; }
  read(fd,orig,n);
  int L=snprintf(msg,sizeof msg,"orig:"); for(int i=0;i<n;i++)L+=snprintf(msg+L,sizeof msg-L,"%02x",orig[i]); L+=snprintf(msg+L,sizeof msg-L,"\n"); write(1,msg,L);
  if(argc>=5){ const char*e=argv[4]; int m=(int)strlen(e)/2; for(int i=0;i<m&&i<n;i++){ unsigned char b=(unsigned char)((hx(e[2*i])<<4)|hx(e[2*i+1])); if(orig[i]!=b){ write(2,"expect mismatch; aborting\n",26); close(fd); return 3; } } }
  if(lseek(fd,off,0)!=off){ write(2,"lseek2 failed\n",14); close(fd); return 1; }
  long w=write(fd,buf,n); close(fd);
  L=snprintf(msg,sizeof msg,"wrote %d bytes at 0x%llx\n",n,off); write(1,msg,L);
  return w==n?0:1;
}
