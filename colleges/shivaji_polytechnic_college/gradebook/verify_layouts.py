"""Optional local browser smoke test using disposable Django test databases.
Run: python -m colleges.shivaji_polytechnic_college.gradebook.verify_layouts
Requires Playwright and an installed Microsoft Edge browser.
"""
import os
os.environ.setdefault('DJANGO_SETTINGS_MODULE','config.settings.development')
import django
django.setup()
from pathlib import Path
from urllib.parse import urlparse
from django.test import TestCase
from django.test.runner import DiscoverRunner
from django.test.utils import setup_test_environment, teardown_test_environment
from playwright.sync_api import sync_playwright
from ..tests.test_learning_analytics import LearningFixture


class LayoutFixture(LearningFixture,TestCase):
    def runTest(self):
        pass


def main():
    setup_test_environment()
    runner=DiscoverRunner(verbosity=0,interactive=False)
    databases=runner.setup_databases()
    fixture=LayoutFixture()
    root=Path(__file__).resolve().parents[1]
    output=root/'gradebook'/'verification'; output.mkdir(exist_ok=True)
    try:
        fixture._pre_setup(); fixture.setUp()
        fixture.quiz_result(); fixture.assignment_result(); session=fixture.completed_session(); fixture.live_class()
        fixture.login(fixture.faculty)
        pages={
            'gradebook':fixture.client.get(fixture.url('gradebook')).content,
            'student-results':fixture.client.get(fixture.url('gradebook_student',offering_id=fixture.offering.pk,student_id=fixture.profile.pk)).content,
            'attendance':fixture.client.get(fixture.url('attendance')).content,
            'register':fixture.client.get(fixture.url('attendance_register',pk=session.pk)).content,
            'live-classes':fixture.client.get(fixture.url('live_classes')).content,
        }
        with sync_playwright() as playwright:
            browser=playwright.chromium.launch(channel='msedge',headless=True)
            page=browser.new_page()
            errors=[]
            page.on('pageerror',lambda error: errors.append(str(error)))
            def route_request(route):
                path=urlparse(route.request.url).path
                if path.startswith('/static/'):
                    relative=path[len('/static/'):]
                    target=(root/'static'/relative).resolve()
                    if not target.is_relative_to((root/'static').resolve()) or not target.is_file():
                        route.fulfill(status=404,body='Not found'); return
                    mime='text/css' if target.suffix=='.css' else 'text/javascript'
                    route.fulfill(status=200,content_type=mime,body=target.read_bytes())
                elif path.strip('/') in pages:
                    route.fulfill(status=200,content_type='text/html',body=pages[path.strip('/')])
                else:
                    route.fulfill(status=404,body='Not found')
            page.route('**/*',route_request)
            for label,width,height in (('desktop',1440,1000),('mobile',390,844)):
                page.set_viewport_size({'width':width,'height':height})
                for name in pages:
                    page.goto('http://lms.local/'+name,wait_until='networkidle')
                    assert page.locator('h1').count()==1, name+' missing title'
                    overflow=page.evaluate('document.documentElement.scrollWidth > window.innerWidth')
                    assert not overflow, name+' overflows '+label
                    if name=='student-results':
                        assert page.locator('#grade-trend circle').count()==2, 'Trend did not render'
                    page.screenshot(path=str(output/(name+'-'+label+'.png')),full_page=True)
                    print(label+': '+name+' passed')
            assert not errors, str(errors)
            browser.close()
        print('10 browser layouts passed; no page overflow or JavaScript errors.')
    finally:
        fixture._post_teardown()
        runner.teardown_databases(databases)
        teardown_test_environment()


if __name__=='__main__':
    main()
