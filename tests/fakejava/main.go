package main
// Simulated Paper server: same log format, ping answer, console and world files.
import ("bufio";"compress/gzip";"encoding/json";"fmt";"io";"net";"os";"path/filepath";"sort";"strings";"sync";"time")
var ( lg *os.File; mu sync.Mutex; players=map[string]bool{}; level="world"; port="25565" )
func out(s string){ mu.Lock(); defer mu.Unlock(); l:=time.Now().Format("[15:04:05]")+" [Server thread/INFO]: "+s; fmt.Println(l); fmt.Fprintln(lg,l) }
func save(){ os.WriteFile(level+"/level.dat",[]byte(fmt.Sprint("saved ",time.Now())),0644) }
func rv(r io.Reader)int{ n:=0; b:=[]byte{0}; for i:=0;i<5;i++{ if _,e:=io.ReadFull(r,b);e!=nil{return -1}; n|=int(b[0]&127)<<(7*i); if b[0]<128{break} }; return n }
func vi(n int)[]byte{ var o []byte; for{ b:=byte(n&127); n>>=7; if n>0{b|=128}; o=append(o,b); if n==0{return o} } }
func main(){
  for _,l:=range strings.Split(rd("server.properties"),"\n"){ k,v,_:=strings.Cut(strings.TrimSpace(l),"="); if k=="level-name"&&v!=""{level=v}; if k=="server-port"&&v!=""{port=v} }
  os.MkdirAll("logs",0755)
  if b,e:=os.ReadFile("logs/latest.log"); e==nil { for i:=1;;i++{ p:=fmt.Sprintf("logs/%s-%d.log.gz",time.Now().Format("2006-01-02"),i); if _,e:=os.Stat(p);e==nil{continue}; f,_:=os.Create(p); g:=gzip.NewWriter(f); g.Write(b); g.Close(); f.Close(); break }; os.Remove("logs/latest.log") }
  lg,_=os.Create("logs/latest.log")
  out("Starting minecraft server version 1.16.1"); time.Sleep(1500*time.Millisecond)
  for _,s:=range []string{"","_nether","_the_end"}{ os.MkdirAll(level+s+"/region",0755); if _,e:=os.Stat(level+s+"/level.dat");e!=nil{ os.WriteFile(level+s+"/level.dat",[]byte("new"),0644); os.WriteFile(level+s+"/region/r.0.0.mca",make([]byte,3000000),0644) } }
  ln,e:=net.Listen("tcp",":"+port); if e!=nil{ out("**** FAILED TO BIND TO PORT!"); os.Exit(1) }
  out("Done (1.500s)! For help, type \"help\"")
  go func(){ for{ c,e:=ln.Accept(); if e!=nil{return}; go func(){ defer c.Close(); r:=bufio.NewReader(c); n:=rv(r); if n<=0{return}; io.CopyN(io.Discard,r,int64(n)); rv(r); mu.Lock(); on:=len(players); mu.Unlock(); j,_:=json.Marshal(map[string]any{"players":map[string]int{"online":on,"max":20}}); b:=append([]byte{0},vi(len(j))...); b=append(b,j...); c.Write(append(vi(len(b)),b...)) }() } }()
  sc:=bufio.NewScanner(os.Stdin)
  for sc.Scan(){ l:=strings.TrimSpace(sc.Text()); f:=strings.SplitN(l," ",2); a:=""; if len(f)>1{a=f[1]}
   switch f[0]{
   case "stop": out("Stopping server"); save(); os.Exit(0)
   case "say": out("[Server] "+a)
   case "save-all": save(); out("Saved the game")
   case "fakejoin": mu.Lock(); players[a]=true; mu.Unlock(); out(a+"[/100.64.0.7:5123] logged in with entity id 12 at ([world]1.0, 64.0, 1.0)"); out(a+" joined the game")
   case "fakeleave": mu.Lock(); delete(players,a); mu.Unlock(); out(a+" lost connection: Disconnected"); out(a+" left the game")
   case "fakelog": out(a)
   case "execute": // as @a run data get entity @s Pos|Dimension
     mu.Lock(); var on []string; for p:=range players{on=append(on,p)}; mu.Unlock(); sort.Strings(on)
     for i,p:=range on{ v:=fmt.Sprintf("[%d.5d, 64.0d, -20.25d]",10*i); if strings.HasSuffix(a,"Dimension"){v=`"minecraft:overworld"`}; out("[Red] "+p+" has the following entity data: "+v) }
   case "data": // get entity @a[name="X",limit=1] Health
     n:=strings.Split(a,`"`)[1]; k:=a[strings.LastIndex(a," ")+1:]
     v:=map[string]string{"Health":"18.5f","foodLevel":"17","XpLevel":"3","Inventory":`[{Slot: 0b, id: "minecraft:iron_axe", Count: 1b, tag: {Damage: 40, Enchantments: [{lvl: 4s, id: "minecraft:efficiency"}], display: {Name: '{"text":"Big \\"axe\\""}'}}}, {Slot: 103b, id: "minecraft:iron_helmet", Count: 1b}, {count: 64, Slot: 9b, id: "minecraft:oak_log"}, {count: 1, Slot: 10b, id: "minecraft:shulker_box", components: {"minecraft:container": [{slot: 0, item: {id: "minecraft:diamond", count: 9}}, {slot: 4, item: {id: "minecraft:bundle", components: {"minecraft:bundle_contents": [{id: "minecraft:dirt", count: 5}]}}}]}}, {Slot: 11b, id: "minecraft:bundle", Count: 1b, tag: {Items: [{id: "minecraft:apple", Count: 3b}, {id: "minecraft:bundle", Count: 1b, tag: {Items: [{id: "minecraft:stone", Count: 7b}]}}]}}]`}[k]
     if v==""{out("Found no elements matching "+k)}else{out("[Red] "+n+" has the following entity data: "+v)}
   case "": default: out("ran: "+l) } }
  if sc.Err()==nil { select{} }
}
func rd(p string)string{ b,_:=os.ReadFile(filepath.Clean(p)); return string(b) }
