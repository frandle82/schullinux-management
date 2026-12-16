import json
import re
#!/usr/bin/env python3
"""Internetsperre auf dem Client: Regeln, Domainprüfung und Filter ohne Root und ohne Netz."""
import asyncio, importlib.machinery, importlib.util, pathlib, socket, ssl, sys, tempfile, unittest
from unittest import mock
ROOT=pathlib.Path(__file__).parents[1]
sys.dont_write_bytecode=True
loader=importlib.machinery.SourceFileLoader('internet',str(ROOT/'client/schullinux-internet'))
net=importlib.util.module_from_spec(importlib.util.spec_from_loader('internet',loader));loader.exec_module(net)

def client_hello(name):
 incoming,outgoing=ssl.MemoryBIO(),ssl.MemoryBIO()
 ctx=ssl.create_default_context()
 if name is None:ctx.check_hostname=False
 tls=ctx.wrap_bio(incoming,outgoing,server_hostname=name)
 try:tls.do_handshake()
 except ssl.SSLWantReadError:pass
 return outgoing.read()

class Writer:
 def __init__(self):self.data=b'';self.closed=False
 def write_eof(self):pass
 def write(self,b):self.data+=b
 async def drain(self):pass
 def close(self):self.closed=True

class InternetTest(unittest.TestCase):
 def run_handle(self,payload,domains=('wikipedia.org',)):
  async def go():
   reader,upstream,writer,up=asyncio.StreamReader(),asyncio.StreamReader(),Writer(),Writer();seen=[]
   reader.feed_data(payload);reader.feed_eof();upstream.feed_data(b'antwort');upstream.feed_eof()
   async def connect(host,port):seen.append((host,port));return upstream,up
   with mock.patch.object(net,'read_domains',lambda:list(domains)):await net.handle(reader,writer,connect)
   return seen,writer.data,up.data
  return asyncio.run(go())
 def test_https_is_filtered_by_server_name(self):
  hello=client_hello('de.wikipedia.org')
  seen,answer,sent=self.run_handle(hello)
  self.assertEqual(seen,[('de.wikipedia.org',443)]);self.assertEqual(sent,hello);self.assertEqual(answer,b'antwort')
  for name in ('wikipedia.org.boese.de','boesewikipedia.org',None):
   self.assertEqual(self.run_handle(client_hello(name))[:2],([],b''),name)
  for target in (b'1.1.1.1',b'boese.de'):
   forged=target+b'\x00x.wikipedia.org';hello=client_hello('a'*len(forged)).replace(b'a'*len(forged),forged)
   self.assertIn(forged,hello);self.assertEqual(self.run_handle(hello)[0],[],target)
   with self.assertRaises(OSError):asyncio.run(net.connect_public(forged.decode(),443))
 def test_http_is_never_forwarded(self):
  seen,answer,sent=self.run_handle(b'GET /wiki?a=1 HTTP/1.1\r\nHost: Wikipedia.org:80\r\n\r\nGET / HTTP/1.1\r\nHost: boese.de\r\n\r\n')
  self.assertEqual((seen,sent),([],b''));self.assertIn(b'301',answer);self.assertIn(b'Location: https://Wikipedia.org/wiki?a=1\r\n',answer)
  for bad in (b'GET / HTTP/1.1\r\nHost: boese.de\r\n\r\n',b'GET / HTTP/1.1\r\nHost: wikipedia.org\r\nHost: boese.de\r\n\r\n'):
   seen,answer,_=self.run_handle(bad);self.assertEqual(seen,[]);self.assertIn(b'403 Forbidden',answer)
 def test_garbage_is_dropped(self):
  for payload in (b'\x16\x03\x01\xff\xff',b'\x16\x03\x01\x00\x02\x01\x00',b'x',b''):
   self.assertEqual(self.run_handle(payload)[0],[])
 def test_private_targets_are_refused(self):
  async def go():
   loop=asyncio.get_running_loop()
   async def fake(host,port,**kw):return [(2,1,6,'',(a,port)) for a in ('127.0.0.1','10.1.1.26','192.168.0.1')]
   with mock.patch.object(loop,'getaddrinfo',fake),self.assertRaises(OSError):await net.connect_public('wikipedia.org',443)
  asyncio.run(go())
 def test_ruleset_only_restricts_the_pupil(self):
  nets,suffixes=net.parse_conf('10.1.1.0/24\n# Kommentar\nfd00::/64\nschule.lan\n');self.assertEqual(suffixes,['schule.lan'])
  rules=net.ruleset(1001,nets)
  for part in ('meta skuid != 1001 accept','ip daddr { 127.0.0.0/8, 10.1.1.0/24 } accept','ip6 daddr { ::1, fd00::/64 } accept','redirect to :812','udp dport 53 redirect to :813','tcp dport 53 redirect to :813','udp dport 53 reject','reject'):self.assertIn(part,rules)
  self.assertTrue(rules.startswith('table inet schullinux_internet {}\ndelete table'))
  self.assertLess(rules.index('udp dport 53 reject'),rules.index('ip daddr { 127.0.0.0/8, 10.1.1.0/24 } accept'))
  pupil=rules[rules.index('chain pupil'):];self.assertTrue(pupil.rstrip().endswith('reject\n }\n}'))
  for part in ('meta skuid 1001 goto pupil','nd-neighbor-solicit'):self.assertIn(part,rules)
  for bad in ('','schule.lan','0.0.0.0/0','::/0','10.0.0.0/8; drop','10.1.1.0/24\n300.1.1.1'):
   with self.assertRaises(ValueError):net.parse_conf(bad)
 def test_chain_names_are_not_nft_keywords(self):
  # "chain redirect" lehnt nft als Syntaxfehler ab; auf dem Testclient ließ sich die Sperre deshalb nicht aktivieren.
  self.assertEqual(re.findall(r'chain (\S+) \{',net.ruleset(1001,net.parse_conf('10.1.1.0/24')[0])),['umleitung','output','pupil'])
 def test_domain_list_is_validated(self):
  self.assertEqual(net.valid_domains(['wikipedia.org']),['wikipedia.org'])
  for bad in (['a.de; rm'],['localhost'],['1.2.3.4'],'a.de',[1],['a.de']*201):
   with self.assertRaises(ValueError):net.valid_domains(bad)
 def query(self,name,kind=1,extra=b''):
  labels=b''.join(bytes([len(p)])+p for p in (x if isinstance(x,bytes) else x.encode() for x in (name if isinstance(name,list) else name.split('.'))))
  return b'\x12\x34\x01\x00\x00\x01\x00\x00\x00\x00\x00\x00'+labels+b'\x00'+kind.to_bytes(2,'big')+b'\x00\x01'+extra
 def resolve(self,packet):
  asked=[]
  async def ask(query,tcp):asked.append(query);return query[:2]+b'\x81\x80ANTWORT'
  with mock.patch.object(net,'read_domains',lambda:['wikipedia.org']),mock.patch.object(net,'school_suffixes',lambda:['schule.de']):
   return asyncio.run(net.resolve(packet,ask=ask)),asked
 def test_dns_resolves_only_allowed_names(self):
  for name in ('wikipedia.org','DE.Wikipedia.org','server','nas.schule.de','drucker.lan'):
   answer,asked=self.resolve(self.query(name,extra=b'GEHEIM'))
   self.assertEqual(answer,b'\x12\x34\x81\x80ANTWORT',name);self.assertNotIn(b'GEHEIM',asked[0]);self.assertNotEqual(len(asked),0)
  for name in ('abc123.tunnel.example','wikipedia.org.boese.de','4.3.2.1.in-addr.arpa'):
   answer,asked=self.resolve(self.query(name,16));self.assertEqual((asked,answer[3]&15),([],3),name)
 def test_dns_withholds_other_record_types(self):
  for kind in (16,65,255):
   answer,asked=self.resolve(self.query('wikipedia.org',kind));self.assertEqual((asked,answer[3]&15,answer[6:8]),([],0,b'\x00\x00'),kind)
  self.assertEqual(len(self.resolve(self.query('_ldap._tcp.schule.de',33))[1]),1)
 def test_dns_drops_malformed_queries(self):
  for packet in (b'',b'x'*16,self.query([b'boese.wikipedia.org']),self.query([b'a b','de']),self.query('wikipedia.org')[:-3],b'\x12\x34\x81\x00'+self.query('wikipedia.org')[4:]):
   self.assertEqual(self.resolve(packet),(None,[]),packet)
 def test_dns_over_real_sockets(self):
  async def go():
   udp=socket.socket(socket.AF_INET,socket.SOCK_DGRAM);udp.bind(('127.0.0.1',0));tcp=socket.create_server(('127.0.0.1',0))
   with mock.patch.object(net,'read_domains',lambda:[]),mock.patch.object(net,'DNS_PORT',tcp.getsockname()[1]):
    task=asyncio.create_task(net.serve([udp,tcp]));await asyncio.sleep(0.05)
    with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as c:
     c.setblocking(False);c.connect(udp.getsockname());loop=asyncio.get_running_loop()
     await loop.sock_sendall(c,self.query('boese.de'));over_udp=await asyncio.wait_for(loop.sock_recv(c,512),5)
    r,w=await asyncio.open_connection(*tcp.getsockname());q=self.query('boese.de');w.write(len(q).to_bytes(2,'big')+q)
    over_tcp=await asyncio.wait_for(r.read(),5);w.close();task.cancel()
   self.assertEqual(over_udp[3]&15,3);self.assertEqual(over_tcp[2:],over_udp)
  asyncio.run(go())
 def test_block_survives_failures(self):
  calls=[]
  with tempfile.TemporaryDirectory() as tmp:
   conf=pathlib.Path(tmp,'conf');conf.write_text('10.1.1.0/24\n');domains=pathlib.Path(tmp,'state','domains')
   done=mock.Mock(returncode=0)
   with mock.patch.multiple(net,CONF=str(conf),STATE_DIR=str(domains.parent),DOMAINS=str(domains),run=lambda a,**k:(calls.append(a),done)[1]):
    def broken():raise OSError('nft')
    with mock.patch.object(net,'apply',broken),self.assertRaises(OSError):net.on('["a.de"]')
    self.assertFalse(domains.exists())
    with mock.patch.object(net,'apply',lambda:self.assertTrue(domains.exists())):net.on('["a.de"]')
    with mock.patch.object(net,'apply',broken),self.assertRaises(OSError):net.on('["b.de"]')
    self.assertTrue(domains.exists())
    done.returncode=1;self.assertEqual(net.check(),1)
    net.off();self.assertFalse(domains.exists());self.assertEqual(net.check(),0)
    with mock.patch.object(net,'apply',lambda:None),self.assertRaises(OSError):net.on('["a.de"]')
    self.assertTrue(domains.exists())
 def test_networks_from_dashboard_replace_config_only_when_valid(self):
  with tempfile.TemporaryDirectory() as tmp:
   conf=pathlib.Path(tmp,'conf');conf.write_text('10.1.1.0/24\n');done=mock.Mock(returncode=0)
   with mock.patch.multiple(net,CONF=str(conf),STATE_DIR=tmp+'/state',DOMAINS=tmp+'/state/domains',run=lambda a,**k:done,apply=lambda:None):
    for bad in (['0.0.0.0/0'],['8.8.8.0/24'],['10.0.0.0/7'],['schule.lan'],['10.2.0.0/16','com'],['10.2.0.0/16','schule.de'],['10.2.0.0/16','eu.org'],['10.2.0.0/16','a'*64+'.lan'],[],['10.2.0.0/16; drop'],'10.2.0.0/16'):
     with self.assertRaises(ValueError,msg=bad):net.on(json.dumps({'domains':[],'networks':bad}))
    self.assertEqual(conf.read_text(),'10.1.1.0/24\n')
    net.on(json.dumps({'domains':['a.de'],'networks':['10.2.0.0/16','schule.lan']}))
    self.assertEqual(conf.read_text(),'10.2.0.0/16\nschule.lan\n')
    def broken():raise OSError('nft')
    with mock.patch.object(net,'apply',broken),self.assertRaises(OSError):net.on(json.dumps({'domains':[],'networks':['192.168.0.0/24']}))
    self.assertEqual(conf.read_text(),'10.2.0.0/16\nschule.lan\n')
 def test_units_keep_login_closed_and_hold_the_port(self):
  s=(ROOT/'client/install-maintenance-client.sh').read_text()
  for needle in ('ConditionPathExists=/var/lib/schullinux-internet/domains','Wants=schullinux-internet-rules.service','ExecStartPre=/usr/local/libexec/schullinux-internet check','FreeBind=yes','org.freedesktop.NetworkManager.settings.modify.','Before=lightdm.service','ListenStream=%s:812','ListenDatagram=%s:813','/proc/net/if_inet6','StartLimitIntervalSec=0'):self.assertIn(needle,s)
  self.assertNotIn('Requires=schullinux',s);self.assertNotIn('try-restart',s);self.assertLess(net.PORT,1024)
 def test_channel_has_only_fixed_actions(self):
  gate=(ROOT/'client/schullinux-maint-gate').read_text();maint=(ROOT/'client/schullinux-maint').read_text()
  for action in ('internet-on','internet-off','internet-status'):
   self.assertIn(f'{action}) exec sudo -n /usr/local/libexec/schullinux-maint {action} ;;',gate);self.assertIn(f'"{action}"',maint)
if __name__=='__main__':unittest.main()
