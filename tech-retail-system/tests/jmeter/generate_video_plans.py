"""Three single-burst scenarios corresponding to the supplied video transcript."""
import json
from pathlib import Path
from xml.etree.ElementTree import Element, SubElement, ElementTree, indent


def prop(parent, name, value, kind='stringProp'):
    element=SubElement(parent,kind,name=name);element.text=str(value);return element


def node(parent, kind, name, gui, enabled=True):
    element=SubElement(parent,kind,guiclass=gui,testclass=kind,testname=name,enabled=str(enabled).lower())
    return element,SubElement(parent,'hashTree')


for scenario in ('homepage','login','order'):
    root=Element('jmeterTestPlan',version='1.2',properties='5.0',jmeter='5.6.3')
    top=SubElement(root,'hashTree')
    plan,pt=node(top,'TestPlan','Video demo: '+scenario,'TestPlanGui')
    prop(plan,'TestPlan.comments','1000 threads, ramp-up 0, one request each. API scenarios require disposable MySQL tables and private fixture CSV; never point order writes at live data. GUI listeners are disabled for CLI load; load JTL files into them offline.')
    args=SubElement(plan,'elementProp',name='TestPlan.user_defined_variables',elementType='Arguments',guiclass='ArgumentsPanel',testclass='Arguments',testname='Variables')
    SubElement(args,'collectionProp',name='Arguments.arguments')
    prop(plan,'TestPlan.functional_mode','false','boolProp')
    group,gt=node(pt,'ThreadGroup',scenario+' users','ThreadGroupGui')
    prop(group,'ThreadGroup.on_sample_error','continue')
    loop=SubElement(group,'elementProp',name='ThreadGroup.main_controller',elementType='LoopController',guiclass='LoopControlPanel',testclass='LoopController',testname='One request per user')
    prop(loop,'LoopController.continue_forever','false','boolProp');prop(loop,'LoopController.loops',1,'intProp')
    prop(group,'ThreadGroup.num_threads','${__P(threads,1000)}')
    prop(group,'ThreadGroup.ramp_time','${__P(ramp,0)}')
    prop(group,'ThreadGroup.scheduler','false','boolProp')
    if scenario != 'homepage':
        data,_=node(gt,'CSVDataSet','Private test accounts and sessions','TestBeanGUI')
        for k,v in {'filename':'${__P(users)}','fileEncoding':'UTF-8','variableNames':'user_no,email,password,client_ip,csrf_cookie,csrf_token,session_cookie,idempotency,warehouse,variant1,variant2,expected_total,expected_customer','delimiter':',','shareMode':'shareMode.all'}.items():prop(data,k,v)
        for k,v in {'quotedData':'true','recycle':'false','stopThread':'true','ignoreFirstLine':'false'}.items():prop(data,k,v,'boolProp')
        cookie,_=node(gt,'CookieManager','Per-user cookies','CookiePanel')
        collection=SubElement(cookie,'collectionProp',name='CookieManager.cookies')
        values={'csrftoken':'${csrf_cookie}'}
        if scenario == 'order':values['sessionid']='${session_cookie}'
        for name,value in values.items():
            c=SubElement(collection,'elementProp',name=name,elementType='Cookie',testname=name)
            for k,v in {'name':name,'value':value,'domain':'127.0.0.1','path':'/'}.items():prop(c,'Cookie.'+k,v)
            prop(c,'Cookie.secure','false','boolProp');prop(c,'Cookie.expires',0,'longProp')
        prop(cookie,'CookieManager.clearEachIteration','false','boolProp')
        header,_=node(gt,'HeaderManager','JSON and session-aware request headers','HeaderPanel')
        headers=SubElement(header,'collectionProp',name='HeaderManager.headers')
        values={'Content-Type':'application/json','Accept':'application/json','X-CSRFToken':'${csrf_token}','X-Forwarded-For':'${client_ip}'}
        if scenario == 'order':values['Idempotency-Key']='${__P(tag,video)}-${idempotency}'
        for name,value in values.items():
            h=SubElement(headers,'elementProp',name='',elementType='Header');prop(h,'Header.name',name);prop(h,'Header.value',value)
    sampler,st=node(gt,'HTTPSamplerProxy',scenario.upper()+' request','HttpTestSampleGui')
    args=SubElement(sampler,'elementProp',name='HTTPsampler.Arguments',elementType='Arguments',guiclass='HTTPArgumentsPanel',testclass='Arguments',testname='Arguments')
    collection=SubElement(args,'collectionProp',name='Arguments.arguments')
    if scenario != 'homepage':
        body='{"email":"${email}","password":"${password}"}' if scenario=='login' else '{"warehouse":${warehouse},"channel":"ONLINE","recipient_name":"JMeter ${user_no}","phone":"0900000000","fulfillment":"PICKUP","payment_method":"COD","items":[{"variant":${variant1},"quantity":1},{"variant":${variant2},"quantity":1}]}'
        arg=SubElement(collection,'elementProp',name='',elementType='HTTPArgument')
        prop(arg,'HTTPArgument.always_encode','false','boolProp');prop(arg,'Argument.value',body);prop(arg,'Argument.metadata','=')
        prop(sampler,'HTTPSampler.postBodyRaw','true','boolProp')
    port='5173' if scenario=='homepage' else '8002'
    path={'homepage':'/','login':'/api/v1/auth/login/','order':'/api/v1/orders/'}[scenario]
    for k,v in {'domain':'127.0.0.1','port':'${__P(port,'+port+')}','protocol':'http','path':path,'method':'GET' if scenario=='homepage' else 'POST','connect_timeout':'5000','response_timeout':'${__P(timeout,90000)}','implementation':'HttpClient4'}.items():prop(sampler,'HTTPSampler.'+k,v)
    for k,v in {'follow_redirects':'false','auto_redirects':'false','use_keepalive':'true','DO_MULTIPART_POST':'false'}.items():prop(sampler,'HTTPSampler.'+k,v,'boolProp')
    sync,_=node(st,'SyncTimer','Release prepared users together','TestBeanGUI')
    prop(sync,'groupSize','${__P(threads,1000)}');prop(sync,'timeoutInMs',30000,'longProp')
    if scenario != 'homepage':
        post,_=node(st,'JSR223PostProcessor','Capture nonsecret result identifiers','TestBeanGUI')
        code="""import groovy.json.JsonSlurper
vars.put('order_id','');vars.put('business_code','')
try {
 def data=new JsonSlurper().parseText(prev.getResponseDataAsString())
 if (data instanceof Map) {
  if(data.id)vars.put('order_id',data.id.toString())
  if(data.code)vars.put('business_code',data.code.toString())
 }
}catch(Exception ignored){}
"""
        for k,v in {'scriptLanguage':'groovy','cacheKey':'true','parameters':'','filename':'','script':code}.items():prop(post,k,v)
    assertion,_=node(st,'JSR223Assertion','Check HTTP and business response','TestBeanGUI')
    expected='201' if scenario=='order' else '200'
    code="import groovy.json.JsonSlurper\ntry {\n assert prev.getResponseCode() == '"+expected+"' : 'Expected HTTP "+expected+"; got ' + prev.getResponseCode()\n"
    if scenario=='homepage':code+=" assert prev.getResponseDataAsString().contains('<div id=\"root\">') : 'Missing SPA root HTML'\n"
    else:
        code+=" def data=new JsonSlurper().parseText(prev.getResponseDataAsString())\n"
        if scenario=='login':code+=" assert data.user.email==vars.get('email') : 'Incorrect login identity'\n assert data.csrfToken : 'Missing rotated CSRF token'\n"
        else:code+=""" assert data.id && data.code && data.status=='PENDING' && data.payment_status=='UNPAID'
 assert data.customer.toString()==vars.get('expected_customer') : 'Incorrect order owner'
 assert data.items.size()==2 : 'Missing order items'
 assert new BigDecimal(data.grand_total)==new BigDecimal(vars.get('expected_total')) : 'Incorrect total'
 assert data.items.every { it.quantity==1 }
"""
    code+="}catch(Throwable e){AssertionResult.setFailure(true);AssertionResult.setFailureMessage(e.toString())}\n"
    for k,v in {'scriptLanguage':'groovy','cacheKey':'true','parameters':'','filename':'','script':code}.items():prop(assertion,k,v)
    for gui,name in [('SummaryReport','Summary Report'),('ViewResultsFullVisualizer','View Results Tree'),('GraphVisualizer','Graph Results')]:
        listener,_=node(gt,'ResultCollector',name+' (load JTL offline)',gui,enabled=False)
        prop(listener,'ResultCollector.error_logging','false','boolProp');prop(listener,'filename','')
    indent(root,space='  ')
    output=Path(__file__).with_name('video-'+scenario+'.jmx')
    ElementTree(root).write(output,encoding='UTF-8',xml_declaration=True)
    print(output.name)
