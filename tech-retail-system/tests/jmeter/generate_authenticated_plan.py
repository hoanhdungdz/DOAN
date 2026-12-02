"""Generate the JMeter session-based soak plan; credentials stay outside Git."""
from pathlib import Path
from xml.etree.ElementTree import Element, SubElement, ElementTree, indent


def prop(parent, name, value, kind='stringProp'):
    item=SubElement(parent,kind,name=name);item.text=str(value);return item


def component(parent, kind, name, gui):
    item=SubElement(parent,kind,guiclass=gui,testclass=kind,testname=name,enabled='true')
    return item,SubElement(parent,'hashTree')


def script(parent, kind, name, code):
    item,tree=component(parent,kind,name,'TestBeanGUI')
    for k,v in {'scriptLanguage':'groovy','parameters':'','filename':'','cacheKey':'true','script':code}.items():prop(item,k,v)
    return item,tree


def sync(parent,name):
    item,_=component(parent,'SyncTimer',name,'TestBeanGUI')
    prop(item,'groupSize','${__P(threads,100)}')
    prop(item,'timeoutInMs','180000','longProp')


def http(parent,label,path,method='GET',body=None,check=None,timeout='10000'):
    item,tree=component(parent,'HTTPSamplerProxy',label,'HttpTestSampleGui')
    args=SubElement(item,'elementProp',name='HTTPsampler.Arguments',elementType='Arguments',guiclass='HTTPArgumentsPanel',testclass='Arguments',testname='Arguments')
    collection=SubElement(args,'collectionProp',name='Arguments.arguments')
    if body is not None:
        arg=SubElement(collection,'elementProp',name='',elementType='HTTPArgument')
        prop(arg,'HTTPArgument.always_encode','false','boolProp')
        prop(arg,'Argument.value',body)
        prop(arg,'Argument.metadata','=')
        prop(item,'HTTPSampler.postBodyRaw','true','boolProp')
    for k,v in {'domain':'${__P(host,127.0.0.1)}','port':'${__P(port,8001)}','protocol':'http','path':path,'method':method,'connect_timeout':'5000','response_timeout':timeout,'implementation':'HttpClient4'}.items():prop(item,'HTTPSampler.'+k,v)
    for k,v in {'follow_redirects':'false','auto_redirects':'false','use_keepalive':'true','DO_MULTIPART_POST':'false'}.items():prop(item,'HTTPSampler.'+k,v,'boolProp')
    if check:
        script(tree,'JSR223Assertion','Validate response', '''import groovy.json.JsonSlurper
try {
 assert prev.getResponseCode() == '200' : 'Expected 200; received ' + prev.getResponseCode()
 def data = new JsonSlurper().parseText(prev.getResponseDataAsString())
''' + check + '''
} catch (Throwable e) {
 AssertionResult.setFailure(true)
 AssertionResult.setFailureMessage(e.toString())
}
''')
    return tree


root=Element('jmeterTestPlan',version='1.2',properties='5.0',jmeter='5.6.3')
top=SubElement(root,'hashTree')
plan,pt=component(top,'TestPlan','100 authenticated customers: concurrent login and soak','TestPlanGui')
prop(plan,'TestPlan.comments','Local API test. 100 unique accounts/cookie jars. X-Forwarded-For simulates distinct identities with current DRF NUM_PROXIES=None; not real distributed network traffic. No throttle/password setting changes. Never send this header to a public service to evade controls.')
variables=SubElement(plan,'elementProp',name='TestPlan.user_defined_variables',elementType='Arguments',guiclass='ArgumentsPanel',testclass='Arguments',testname='Variables')
SubElement(variables,'collectionProp',name='Arguments.arguments')
prop(plan,'TestPlan.functional_mode','false','boolProp')
prop(plan,'TestPlan.serialize_threadgroups','true','boolProp')
tg,tt=component(pt,'ThreadGroup','Authenticated customers','ThreadGroupGui')
prop(tg,'ThreadGroup.on_sample_error','continue')
loop=SubElement(tg,'elementProp',name='ThreadGroup.main_controller',elementType='LoopController',guiclass='LoopControlPanel',testclass='LoopController',testname='Once per customer')
prop(loop,'LoopController.continue_forever','false','boolProp');prop(loop,'LoopController.loops','1','intProp')
prop(tg,'ThreadGroup.num_threads','${__P(threads,100)}')
prop(tg,'ThreadGroup.ramp_time','${__P(ramp,10)}')
prop(tg,'ThreadGroup.scheduler','false','boolProp')
prop(tg,'ThreadGroup.same_user_on_next_iteration','true','boolProp')
csv,_=component(tt,'CSVDataSet','Unique customer accounts (private CSV)','TestBeanGUI')
for k,v in {'filename':'${__P(users)}','fileEncoding':'UTF-8','variableNames':'email,password,client_ip,product_slug','delimiter':',','shareMode':'shareMode.all'}.items():prop(csv,k,v)
for k,v in {'quotedData':'true','recycle':'false','stopThread':'true','ignoreFirstLine':'false'}.items():prop(csv,k,v,'boolProp')
cookies,_=component(tt,'CookieManager','Independent session cookie jar','CookiePanel')
SubElement(cookies,'collectionProp',name='CookieManager.cookies')
prop(cookies,'CookieManager.clearEachIteration','false','boolProp');prop(cookies,'CookieManager.controlledByThreadGroup','false','boolProp')
headers,_=component(tt,'HeaderManager','JSON, CSRF and simulated client IP','HeaderPanel')
collection=SubElement(headers,'collectionProp',name='HeaderManager.headers')
for k,v in {'Content-Type':'application/json','Accept':'application/json','X-CSRFToken':'${csrfToken}','X-Forwarded-For':'${client_ip}'}.items():
    h=SubElement(collection,'elementProp',name='',elementType='Header');prop(h,'Header.name',k);prop(h,'Header.value',v)

http(tt,'AUTH 01 CSRF','/api/v1/auth/csrf/',check="assert data.csrfToken; vars.put('csrfToken', data.csrfToken)")
login=http(tt,'AUTH 02 Login','/api/v1/auth/login/','POST','{"email":"${email}","password":"${password}"}',timeout='120000',check="""
 assert data.user.email == vars.get('email') : 'Login identity mismatch'
 assert data.csrfToken
 vars.put('csrfToken',data.csrfToken)
 vars.put('auth_ok','true')
 props.putIfAbsent('auth100.logins',new java.util.concurrent.ConcurrentHashMap())
 props.get('auth100.logins').put(vars.get('email'),data.user.id)
""")
sync(login,'Release all login requests together')
_,barrier=script(tt,'JSR223Sampler','CONTROL All users authenticated',"""
def count=props.get('auth100.logins')?.size() ?: 0
def expected=Integer.parseInt(props.getProperty('threads','100'))
def okay=count==expected && vars.get('auth_ok')=='true'
SampleResult.setResponseCode(okay ? '200' : '503')
SampleResult.setSuccessful(okay)
SampleResult.setResponseData('{"authenticated_users":'+count+',"expected":'+expected+'}', 'UTF-8')
if (okay) {
 props.putIfAbsent('auth100.deadline',System.currentTimeMillis()+Long.parseLong(props.getProperty('hold','600'))*1000L)
} else {
 ctx.getThread().stop()
}
""")
sync(barrier,'Wait for all login responses')
hold,ht=component(tt,'WhileController','Hold authenticated load for requested duration','WhileControllerGui')
prop(hold,'WhileController.condition',"${__groovy(System.currentTimeMillis() < Long.parseLong((props.get('auth100.deadline') ?: '0').toString()) && vars.get('auth_ok') == 'true')}")
timer,_=component(ht,'UniformRandomTimer','Think time: 4.5 to 5.5 seconds per request','UniformRandomTimerGui')
prop(timer,'ConstantTimer.delay','${__P(think,4500)}');prop(timer,'RandomTimer.range','${__P(jitter,1000)}')
http(ht,'SOAK 01 Session identity','/api/v1/auth/me/',check="assert data.user && data.user.email == vars.get('email') : 'Missing or leaked session identity'")
pagination="""assert data.count instanceof Number && data.results instanceof List
assert data.results.size()>0 && data.results.size()<=12
data.results.each { assert it.id && it.slug && it.name && it.is_active }
"""
http(ht,'SOAK 02 Product list','/api/v1/products/?page_size=12',check=pagination)
http(ht,'SOAK 03 Search laptop','/api/v1/products/?search=laptop&page_size=12',check=pagination+"data.results.each { assert it.name.toLowerCase().contains('laptop') || it.brand_name.toLowerCase().contains('laptop') }")
http(ht,'SOAK 04 Filter price','/api/v1/products/?search=laptop&price_max=15000000&sort=price&page_size=12',check=pagination+"data.results.each { assert it.variants.any { v -> v.is_active && new BigDecimal(v.price)<=15000000 } }")
http(ht,'SOAK 05 Product detail','/api/v1/products/${product_slug}/',check="assert data.slug==vars.get('product_slug'); assert data.variants instanceof List && data.specifications instanceof List")
http(tt,'AUTH 03 Logout','/api/v1/auth/logout/','POST','{}',check="assert data.message")
http(tt,'AUTH 04 Logged out','/api/v1/auth/me/',check="assert data.user==null : 'Session persisted after logout'")

indent(root,space='  ')
output=Path(__file__).with_name('authenticated-soak.jmx')
ElementTree(root).write(output,encoding='UTF-8',xml_declaration=True)
print(output.name)
