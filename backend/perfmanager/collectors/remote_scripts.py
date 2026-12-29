"""원격 수집에 쓰는 명령. docs/tasks/29-remote-os.md의 블록을 글자 그대로 옮겼다(바꾸면 안 된다)."""

WINDOWS_INFO_SCRIPT = r'''$ErrorActionPreference='Stop';$ProgressPreference='SilentlyContinue'
[Console]::OutputEncoding=New-Object Text.UTF8Encoding $false
try{
Add-Type -Namespace P -Name H -MemberDefinition '[DllImport("pdh.dll",CharSet=CharSet.Unicode)]public static extern int PdhLookupPerfNameByIndexW(string m,uint i,System.Text.StringBuilder b,ref uint s);'
$n=@{};foreach($i in 238,6,4,1382,234,220,222,510,264,506){$b=New-Object Text.StringBuilder 512;$s=[uint32]512;if([P.H]::PdhLookupPerfNameByIndexW([NullString]::Value,$i,$b,[ref]$s) -eq 0){$n["$i"]=$b.ToString()}}
$c=[Globalization.CultureInfo]::InvariantCulture;$f='yyyy-MM-dd HH:mm:ss.fff'
$m=[int64](Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory
$t=[DateTime]::Now
@{names=$n;mem=$m;oem=[Globalization.CultureInfo]::InstalledUICulture.TextInfo.OEMCodePage;local=$t.ToString($f,$c);utc=$t.ToUniversalTime().ToString($f,$c)}|ConvertTo-Json -Compress}catch{Write-Output ('ERR '+$_.Exception.GetType().Name);exit 3}
'''

MAC_SCRIPT = r'''export LC_ALL=C TZ=UTC0
[ "$(uname -s)" = Darwin ] || exit 5
command -v perl >/dev/null 2>&1 || exit 4
top -l @C1@ -s @I@ -n 0 2>/dev/null | perl -ne '$|=1;if(m{^(\d{4}/\d\d/\d\d \d\d:\d\d:\d\d)}){$t=$1}elsif(/^CPU usage:.*?([\d.]+)% idle/){print "C $t $1\n" if $k++}' &
perl -MTime::HiRes=time,sleep -e '$|=1;($i,$c)=@ARGV;$m=`sysctl -n hw.memsize`;$m=~s/\s//g;printf "H %.3f %s\n",time,$m||"-";$n=int(time)+1.5;for(1..$c){$d=$n-time;sleep($d) if $d>0;$t=time;$v=`vm_stat`;($p)=$v=~/page size of (\d+)/;@g=map{$v=~/^$_:\s+(\d+)/m?$1:undef}("Pages wired down","Anonymous pages","Pages purgeable","Pages occupied by compressor");$u=(grep{!defined}$p,@g)?"-":$p*($g[0]+$g[1]-$g[2]+$g[3]);$x=`ioreg -r -c IOBlockStorageDriver -w 0`;$r=$w=$q=0;$r+=$1,$q++ while $x=~/"Bytes \(Read\)"=(\d+)/g;$w+=$1 while $x=~/"Bytes \(Write\)"=(\d+)/g;$a=$b=$e=0;for(split/\n/,`netstat -ibn`){next unless /^en\d+\*?\s.*<Link#/;@f=split;$a+=$f[-5];$b+=$f[-2];$e++}printf "M %.3f %s %d %s %s %d %s %s\n",$t,$u,$q,$r,$w,$e,$a,$b;$n+=$i;$n+=$i while $n<time}' @I@ @C@
'''
