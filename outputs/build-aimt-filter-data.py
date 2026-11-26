import collections
import json
import pathlib
import re

root = pathlib.Path(__file__).parent
candidates = json.loads(pathlib.Path(r'C:/Users/suzhang/.codex/tmp/aimt-space9-name-candidates.json').read_text(encoding='utf-8'))
selected = [row for row in candidates if re.search(r'(?:^|[^a-z])aim[- _]?t(?=$|[^a-z])', row['Name'], re.I)]
assert len(selected) == 573
assert len({row['Id'] for row in selected}) == 570
assert collections.Counter(row['Status'] for row in selected) == {'Released': 386, 'Draft': 187}

def tool(name):
    for pattern, label in [(r'amps|sccm', 'AMPS (SCCM)'), (r'dashcli', 'DashCli'), (r'\bacms\b|_acms', 'ACMS'), (r'\badmp\b|_admp', 'ADMP'), (r'\bamc\b|_amc', 'AMC'), (r'\bams\b|_ams_', 'AMS'), (r'^bios_qa', 'BIOS QA')]:
        if re.search(pattern, name, re.I): return label
    return 'Unspecified'

def feature(name):
    for pattern, label in [
        (r'cloud.?wake', 'Cloud wakeup'),
        (r'winre|recovery|safe.?mode', 'WinRE and recovery KVM'),
        (r'disk.?wipe|diskwipe|\brdw\b', 'Remote disk wipe'),
        (r'bios.?update|firmware|capsule', 'Firmware and BIOS update'),
        (r'\bamf\b|_amf_|sprite.?border', 'AMF display and KVM'),
        (r'kvm|vnc', 'KVM'),
        (r'usbr|usb.?redirection', 'USB redirection'),
        (r'tcr|text.?redirection|text.?direction', 'Text redirection'),
        (r'provision|prerequisite|setup', 'Provisioning and setup'),
        (r'inventory|enumerat|instances|instance |list.all|list.one|display.all|display.single', 'Inventory and profiles'),
        (r'discover|credential|subscribe|unsubscribe|indication', 'Discovery and authentication'),
        (r'power.?control|apply.power|_power_|dash.?wake|functionality.after|resume|reboot|hibernate|sleep|s0i3|soi3|_s4|_s5', 'Power resume and stability'),
        (r'wireless|wlan|wifi|wi-fi|network|ssid|wpa', 'Wireless and networking'),
        (r'power|boot|resume|reboot|hibernate|sleep|s0i3|soi3|s3|s4|s5|z.state|mpm|nrc', 'Power resume and stability'),
        (r'install|service', 'AMS service'),
    ]:
        if re.search(pattern, name, re.I): return label
    return 'General AIM-T'

assert feature('AIM-T USBR Test by DashCli (WLAN only)') == 'USB redirection'
assert feature('AIM-T Power Control Test by DashCli (WLAN only)') == 'Power resume and stability'
assert feature('AIM-T BIOSKVM Test by DashCli (WLAN only)') == 'KVM'
data = [dict(id=r['Id'],name=r['Name'],status=r['Status'],v=r['VersionNumber'],r=r['RevisionNumber'],released=r.get('LatestReleaseRev'),tool=tool(r['Name']),feature=feature(r['Name'])) for r in selected]
(root/'aimt-test-cases-filter-data.json').write_text(json.dumps(data, ensure_ascii=False, separators=(',', ':')), encoding='utf-8')
path = root/'aimt-test-cases-filter.html'
template = path.read_text(encoding='utf-8')
if '__AIMT_CASE_DATA__' not in template:
    template = re.sub(r'(<script id="aimt-case-data-9" type="application/json">).*?(</script>)', lambda m: m[1]+'__AIMT_CASE_DATA__'+m[2], template, flags=re.S)
encoded = json.dumps(data, ensure_ascii=False, separators=(',', ':')).replace('<', '\\u003c')
path.write_text(template.replace('__AIMT_CASE_DATA__', encoded), encoding='utf-8')
print(json.dumps({'rows':len(data),'cases':len({r['id'] for r in data}),'bytes':path.stat().st_size,'tools':dict(collections.Counter(r['tool'] for r in data)),'features':dict(collections.Counter(r['feature'] for r in data))}))
