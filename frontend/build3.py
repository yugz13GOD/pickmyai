import re, json
t=open('template3.html').read()
i2=open('index2.html').read()
data=re.search(r'^const D = (.*);$', i2, re.M).group(1)
tp=open('template.html').read()
parse=tp[tp.index('const KW ='):tp.index('$("#parseBtn")')]
top='<div class="top"><div><button class="brand" data-go="home">(PICKMY_AI)</button><span class="ver">[ v2.0 ]</span></div><nav aria-label="Main"><button data-go="home">home</button><button data-go="start">get started</button><button data-go="compare">compare</button><button data-go="compare" data-agents="1">agents</button></nav></div>'
rep={'__DATA__':data,'__ENGINE__':open('engine_core.js').read(),'__PARSE__':parse,'__FIBER__':open('fiber.js').read(),'__IRIS__':open('iris.js').read(),'__TOP__':top}
rep2={'__CAMPUS__':open('campus.js').read().replace('__UNIS__', json.dumps(open('unis.txt').read()).replace('</','<\\/'))}
for k,v in rep2.items(): t=t.replace(k,v)
for k,v in rep.items(): t=t.replace(k,v)
open('index3.html','w').write(t)
print(len(t))
