from pathlib import Path
import sys
sys.path.insert(0,str(Path('desktop').resolve()))
import external_tabs as t
class Model(t.Selector):
 def __init__(self): self.owner=':test';self.rows=[(':embedded','/embedded'),(':test','/one'),(':test','/two')]
 def request(self,node,iface,op,*args):
  if op=='GetChildren':return self.rows
  if op=='GetRole':return t._TAB
  if op=='GetState':return [(1<<t._ENABLED)|((1<<t._SELECTED) if node[1]=='/one' else 0)]
m=Model()
tabs,cur=m.tabs((':test','/tabBar'))
index,node=tabs[1-cur]
print('index returned',index,'node',node,'at raw child index',m.rows[index])
assert m.rows[index]==node
