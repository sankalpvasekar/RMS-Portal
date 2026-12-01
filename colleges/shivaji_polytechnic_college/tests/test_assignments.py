import io
import tempfile
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connections, transaction, IntegrityError
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from ..models import College, CollegeAccount, StudentProfile, CourseEnrollment, Assignment, AssignmentGroup, AssignmentMembership, AssignmentSubmission, AssignmentVersion, AssignmentFile, AssignmentEvaluation, AssignmentResult, AssignmentPublication, AssignmentCompletion, AssignmentNotification
from ..assignments import services as s
from ..assignments.forms import AssignmentForm
from . import test_quizzes as quiz_tests


class AssignmentTests(TestCase):
    databases = {'default','college_001'}
    make_account = quiz_tests.QuizSystemTests.make_account
    make_question = quiz_tests.QuizSystemTests.make_question
    make_quiz = quiz_tests.QuizSystemTests.make_quiz

    def setUp(self):
        quiz_tests.QuizSystemTests.setUp(self)
        self.a = Assignment(college=self.college,owner=self.faculty,offering=self.offering,unit=self.unit,topic=self.topic,title='Advanced assignment',instructions_url='https://drive.google.com/file/d/instructions/view',maximum_marks=20,deadline=timezone.now()+timedelta(days=2),status='published')
        s.save_assignment(self.a,self.faculty)
        self.tmp = tempfile.TemporaryDirectory()
        self.storage = override_settings(ASSIGNMENT_PRIVATE_ROOT=self.tmp.name)
        self.storage.enable(); self.addCleanup(self.storage.disable); self.addCleanup(self.tmp.cleanup)

    def student2(self):
        account = self.make_account('student','ENR-2','Second student')
        student = StudentProfile.objects.create(account=account,department=self.department,program_class=self.program_class,academic_year=self.year,division=self.division)
        CourseEnrollment.objects.create(offering=self.offering,student_id=account.pk,student_profile=student)
        return student

    def version(self,text='A thoughtful analysis of computer programming with examples.'):
        return s.submit(self.a.pk,self.profile,text,confirmed=True)

    def login(self,actor):
        session = self.client.session; session['college_001_account_id']=actor.pk; session['college_001_role']=actor.role; session.save()

    def url(self,name,**kwargs):
        return reverse('college_001:'+name,kwargs=kwargs)

    def group(self,mode='self'):
        self.a.group_mode=mode; self.a.max_group_size=2; s.save_assignment(self.a,self.faculty)
        return s.create_group(self.a.pk,self.faculty,'Team A')

    def test_create_and_validate_drive_links(self):
        self.assertEqual(self.a._state.db,'college_001')
        self.a.instructions_url='https://example.com/file'
        with self.assertRaises(ValidationError): s.save_assignment(self.a,self.faculty)

    def test_edit_schedule_archive(self):
        self.a.status='scheduled'; self.a.scheduled_at=timezone.now()+timedelta(hours=1); s.save_assignment(self.a,self.faculty)
        self.assertFalse(self.a.available())
        self.a.scheduled_at=timezone.now()-timedelta(hours=1); s.save_assignment(self.a,self.faculty)
        self.assertTrue(self.a.available())
        self.a.status='archived'; s.save_assignment(self.a,self.faculty)
        with self.assertRaises(PermissionDenied): self.version()

    def test_unit_topic_relationships(self):
        from ..models import Unit
        other = Unit.objects.create(offering=self.offering,title='Other')
        self.a.unit=other
        with self.assertRaises(ValidationError): s.save_assignment(self.a,self.faculty)

    def test_criteria_configuration(self):
        self.a.criteria=[{'name':'Analysis','maximum':10}]
        with self.assertRaises(ValidationError): s.save_assignment(self.a,self.faculty)

    def test_manual_draft_save(self):
        sub=s.save_draft(self.a.pk,self.profile,'Draft')
        self.assertEqual(sub.draft_text,'Draft'); self.assertEqual(sub.versions.count(),0)

    def test_autosave_endpoint(self):
        self.login(self.student_account)
        response=self.client.post(self.url('assignment_autosave',pk=self.a.pk),{'text':'Autosaved'})
        self.assertEqual(response.status_code,200); self.assertTrue(response.json()['saved'])
        self.assertEqual(AssignmentSubmission.objects.get().draft_text,'Autosaved')

    def test_submission_confirmation_and_receipt(self):
        with self.assertRaises(ValidationError): s.submit(self.a.pk,self.profile,'text')
        v=self.version(); self.assertTrue(v.receipt); self.assertEqual(v.number,1)
        self.assertEqual(v.member_ids,[self.profile.pk])

    def test_empty_submission_rejected(self):
        with self.assertRaises(ValidationError): self.version(' ')

    def test_file_not_allowed_for_text(self):
        with self.assertRaises(ValidationError): s.submit(self.a.pk,self.profile,'text',[SimpleUploadedFile('x.txt',b'abc')],confirmed=True)

    def test_file_validation_and_private_download(self):
        self.a.submission_type='both'; self.a.permitted_extensions=['txt']; s.save_assignment(self.a,self.faculty)
        v=s.submit(self.a.pk,self.profile,'text',[SimpleUploadedFile('work.txt',b'extracted text')],confirmed=True)
        f=v.files.get(); self.assertIn('extracted text',v.extracted_text); self.assertEqual(f.size,14)
        self.assertTrue(Path(f.file.path).is_relative_to(Path(self.tmp.name)))
        self.login(self.student_account); response=self.client.get(self.url('assignment_download',pk=f.pk))
        self.assertEqual(response.status_code,200); self.assertEqual(response['Cache-Control'],'private, no-store'); response.close()
        other=self.student2(); self.login(other.account)
        self.assertEqual(self.client.get(self.url('assignment_download',pk=f.pk)).status_code,403)
        self.login(self.faculty); response=self.client.get(self.url('assignment_download',pk=f.pk)); self.assertEqual(response.status_code,200); response.close()

    def test_file_count_size_extension_and_content(self):
        self.a.submission_type='file'; self.a.permitted_extensions=['pdf']; self.a.max_files=1; self.a.max_file_bytes=100; s.save_assignment(self.a,self.faculty)
        for files in ([SimpleUploadedFile('x.exe',b'abc')],[SimpleUploadedFile('x.pdf',b'not pdf')],[SimpleUploadedFile('x.pdf',b'x'*101)],[SimpleUploadedFile('a.pdf',b'a'),SimpleUploadedFile('b.pdf',b'b')],[]):
            with self.subTest(files=len(files)):
                with self.assertRaises(ValidationError): s.submit(self.a.pk,self.profile,'',files,confirmed=True)
        self.assertEqual(AssignmentVersion.objects.count(),0)

    def test_deadline_exact_boundary_and_draft(self):
        with self.assertRaises(ValidationError): s.submit(self.a.pk,self.profile,'text',confirmed=True,now=self.a.deadline)
        with self.assertRaises(ValidationError): s.save_draft(self.a.pk,self.profile,'draft',now=self.a.deadline)
        self.assertFalse(AssignmentVersion.objects.exists())

    def test_class_extension_and_audit(self):
        deadline=self.a.deadline+timedelta(days=1)
        e=s.extend_deadline(self.a.pk,self.faculty,deadline,'Class needs another day')
        self.assertEqual(s.effective_deadline(self.a,self.profile),deadline)
        self.assertEqual(e.previous_deadline,self.a.deadline)
        with self.assertRaises(ValidationError): s.extend_deadline(self.a.pk,self.faculty,deadline+timedelta(days=1),'')
        with self.assertRaises(ValidationError): e.delete()

    def test_division_extension(self):
        deadline=self.a.deadline+timedelta(days=1)
        s.extend_deadline(self.a.pk,self.faculty,deadline,'Division extension',self.division)
        self.assertEqual(s.effective_deadline(self.a,self.profile),deadline)

    def test_direct_deadline_edit_rejected(self):
        self.a.deadline += timedelta(days=1)
        with self.assertRaises(ValidationError): s.save_assignment(self.a,self.faculty)

    def test_reminders_deduplicated(self):
        self.assertEqual(s.send_reminders(now=self.a.deadline-timedelta(hours=23)),1)
        self.assertEqual(s.send_reminders(now=self.a.deadline-timedelta(hours=23)),0)
        self.assertEqual(s.send_reminders(now=self.a.deadline-timedelta(minutes=50)),1)
        self.assertEqual(AssignmentNotification.objects.count(),2)

    def test_faculty_created_group(self):
        g=self.group('faculty'); s.change_membership(g.pk,self.profile,self.faculty)
        other=self.student2()
        with self.assertRaises(PermissionDenied): s.change_membership(g.pk,other,other.account)

    def test_self_selection_one_group_and_size(self):
        g=self.group(); s.change_membership(g.pk,self.profile,self.student_account)
        other=self.student2(); s.change_membership(g.pk,other,other.account)
        g2=s.create_group(self.a.pk,self.faculty,'Team B')
        with self.assertRaises(ValidationError): s.change_membership(g2.pk,self.profile,self.student_account)
        self.assertEqual(g.memberships.count(),2)

    def test_group_membership_lock_and_submission(self):
        g=self.group(); other=self.student2()
        s.change_membership(g.pk,self.profile,self.student_account); s.change_membership(g.pk,other,other.account)
        v=self.version(); self.assertEqual(set(v.member_ids),{self.profile.pk,other.pk})
        self.a.refresh_from_db(); self.assertTrue(self.a.membership_locked)
        with self.assertRaises(ValidationError): s.change_membership(g.pk,self.profile,self.student_account,leave=True)
        with self.assertRaises(ValidationError): self.a.membership_locked=False; s.save_assignment(self.a,self.faculty)

    def test_group_minimum_size(self):
        g=self.group(); self.a.min_group_size=2; s.save_assignment(self.a,self.faculty)
        s.change_membership(g.pk,self.profile,self.student_account)
        with self.assertRaises(ValidationError): self.version()

    def test_group_same_marks(self):
        g=self.group(); other=self.student2()
        s.change_membership(g.pk,self.profile,self.student_account); s.change_membership(g.pk,other,other.account)
        v=self.version(); s.evaluate(v.pk,self.faculty,marks=17,feedback='Good analysis')
        s.publish(self.a.pk,self.faculty,student_id=self.profile.pk,confirmation='PUBLISH')
        self.assertEqual(list(AssignmentResult.objects.values_list('marks',flat=True)),[Decimal(17),Decimal(17)])

    def test_group_individual_grading(self):
        g=self.group(); self.a.individual_grading=True; s.save_assignment(self.a,self.faculty); other=self.student2()
        s.change_membership(g.pk,self.profile,self.student_account); s.change_membership(g.pk,other,other.account)
        v=self.version()
        s.evaluate(v.pk,self.faculty,marks=12,feedback='Individual feedback',student_id=self.profile.pk)
        s.publish(self.a.pk,self.faculty,student_id=self.profile.pk,confirmation='PUBLISH')
        self.assertEqual(AssignmentResult.objects.count(),1)
        with self.assertRaises(ValidationError): s.authorize_resubmission(v.submission_id,self.faculty,'More work')

    def test_direct_grading_bounds(self):
        v=self.version()
        for marks in (-1,21,'NaN','Infinity','3.123'):
            with self.subTest(marks=marks):
                with self.assertRaises(ValidationError): s.evaluate(v.pk,self.faculty,marks=marks,feedback='Feedback')
        s.evaluate(v.pk,self.faculty,marks=18,feedback='Well done')
        self.assertEqual(v.evaluations.get().marks,18)

    def test_criteria_grading_total(self):
        self.a.criteria=[{'name':'Content','maximum':12},{'name':'Style','maximum':8}]; s.save_assignment(self.a,self.faculty)
        v=self.version(); s.evaluate(v.pk,self.faculty,criteria_marks={'Content':10,'Style':6},feedback='Good')
        self.assertEqual(v.evaluations.get().marks,16)
        with self.assertRaises(ValidationError): s.evaluate(v.pk,self.faculty,criteria_marks={'Content':13,'Style':0},feedback='Invalid')
        with self.assertRaises(ValidationError): s.evaluate(v.pk,self.faculty,criteria_marks={'Content':10},feedback='Incomplete')

    def test_text_similarity(self):
        v=self.version(); other=self.student2()
        s.submit(self.a.pk,other,v.text,confirmed=True)
        matches=s.similarity(v,self.faculty)
        self.assertEqual(matches[0]['percentage'],100); self.assertTrue(matches[0]['matching_text'])

    def test_pdf_and_docx_extract(self):
        from reportlab.pdfgen import canvas
        from docx import Document
        self.a.submission_type='file'; self.a.permitted_extensions=['pdf','docx']; s.save_assignment(self.a,self.faculty)
        pdf=io.BytesIO(); c=canvas.Canvas(pdf); c.drawString(40,700,'Shared assignment analysis for similarity'); c.save()
        doc=Document(); doc.add_paragraph('Shared assignment analysis for similarity'); word=io.BytesIO(); doc.save(word)
        v=s.submit(self.a.pk,self.profile,'',[SimpleUploadedFile('work.pdf',pdf.getvalue())],confirmed=True)
        other=self.student2(); v2=s.submit(self.a.pk,other,'',[SimpleUploadedFile('work.docx',word.getvalue())],confirmed=True)
        self.assertIn('Shared assignment',v.extracted_text); self.assertIn('Shared assignment',v2.extracted_text)
        self.assertGreater(s.similarity(v,self.faculty)[0]['percentage'],90)

    def test_resubmission_authorization_and_history(self):
        self.a.resubmission_limit=1; s.save_assignment(self.a,self.faculty)
        v=self.version()
        with self.assertRaises(ValidationError): self.version('New version')
        with self.assertRaises(ValidationError): s.authorize_resubmission(v.submission_id,self.faculty,'')
        s.authorize_resubmission(v.submission_id,self.faculty,'Revise analysis')
        v2=self.version('Revised analysis'); self.assertEqual(v2.number,2); self.assertEqual(v2.submission.versions.count(),2)
        with self.assertRaises(ValidationError): s.authorize_resubmission(v2.submission_id,self.faculty,'Again')
        with self.assertRaises(ValidationError): self.version('Third')
        with self.assertRaises(ValidationError): s.evaluate(v.pk,self.faculty,marks=10,feedback='Old')

    def test_unlimited_resubmission_still_requires_each_grant(self):
        self.a.resubmission_limit=-1; s.save_assignment(self.a,self.faculty)
        v=self.version()
        for number in range(2,5):
            s.authorize_resubmission(v.submission_id,self.faculty,'Revise'); v=self.version(str(number)); self.assertEqual(v.number,number)
            with self.assertRaises(ValidationError): self.version('Unauthorized')

    def test_publish_confirmation_and_incomplete_blocked(self):
        v=self.version()
        with self.assertRaises(ValidationError): s.publish(self.a.pk,self.faculty,confirmation='PUBLISH')
        s.evaluate(v.pk,self.faculty,marks=15,feedback='Feedback')
        with self.assertRaises(ValidationError): s.publish(self.a.pk,self.faculty,confirmation='')
        s.publish(self.a.pk,self.faculty,confirmation='PUBLISH')
        self.assertEqual(AssignmentResult.objects.get().feedback,'Feedback')
        self.assertEqual(AssignmentPublication.objects.get().student_ids,[self.profile.pk])

    def test_only_latest_version_publish(self):
        self.a.resubmission_limit=1; s.save_assignment(self.a,self.faculty)
        v=self.version(); s.evaluate(v.pk,self.faculty,marks=15,feedback='First')
        s.authorize_resubmission(v.submission_id,self.faculty,'Improve'); v2=self.version('Second')
        with self.assertRaises(ValidationError): s.publish(self.a.pk,self.faculty,confirmation='PUBLISH')
        s.evaluate(v2.pk,self.faculty,marks=18,feedback='Second feedback'); s.publish(self.a.pk,self.faculty,confirmation='PUBLISH')
        self.assertEqual(AssignmentResult.objects.get().version_id,v2.pk)

    def test_permanent_result_and_feedback_lock(self):
        v=self.version(); s.evaluate(v.pk,self.faculty,marks=15,feedback='Original'); s.publish(self.a.pk,self.faculty,confirmation='PUBLISH')
        result=AssignmentResult.objects.get()
        with self.assertRaises(ValidationError): result.feedback='Changed'; result.save()
        with self.assertRaises(ValidationError): AssignmentResult.objects.filter(pk=result.pk).update(marks=0)
        with self.assertRaises(ValidationError): result.delete()
        with self.assertRaises(ValidationError): s.evaluate(v.pk,self.faculty,marks=0,feedback='Changed')
        with self.assertRaises(ValidationError): s.authorize_resubmission(v.submission_id,self.faculty,'Change')
        with self.assertRaises(ValidationError): self.version('Change')
        with self.assertRaises(IntegrityError):
            with transaction.atomic(using='college_001'):
                AssignmentEvaluation.objects.filter(version=v).update(feedback='Bypass')
        with self.assertRaises(IntegrityError):
            with transaction.atomic(using='college_001'):
                with connections['college_001'].cursor() as cursor:
                    cursor.execute('UPDATE college_001_assignmentresult SET marks=0 WHERE id=%s',[result.pk])

    def test_publication_audit_immutable(self):
        v=self.version(); s.evaluate(v.pk,self.faculty,marks=10,feedback='Fine'); event=s.publish(self.a.pk,self.faculty,confirmation='PUBLISH')
        with self.assertRaises(ValidationError): event.save()
        with self.assertRaises(ValidationError): AssignmentPublication.objects.all().delete()

    def test_completion_submission_and_result(self):
        self.version(); self.assertTrue(AssignmentCompletion.objects.filter(assignment=self.a,student=self.profile).exists())

    def test_completion_on_result(self):
        self.a.completion_rule='result'; s.save_assignment(self.a,self.faculty)
        v=self.version(); self.assertFalse(AssignmentCompletion.objects.exists())
        s.evaluate(v.pk,self.faculty,marks=10,feedback='Done'); s.publish(self.a.pk,self.faculty,confirmation='PUBLISH')
        self.assertTrue(AssignmentCompletion.objects.exists())

    def test_enrollment_required(self):
        CourseEnrollment.objects.filter(offering=self.offering).update(is_active=False)
        with self.assertRaises(PermissionDenied): self.version()
        with self.assertRaises(PermissionDenied): s.save_draft(self.a.pk,self.profile,'Draft')

    def test_faculty_ownership(self):
        other=self.make_account('faculty','EMP-X','Other faculty')
        with self.assertRaises(PermissionDenied): s.faculty_access(self.a,other)
        with self.assertRaises(PermissionDenied): s.extend_deadline(self.a.pk,other,self.a.deadline+timedelta(days=1),'Reason')

    def test_cross_college_isolation(self):
        other=College.objects.create(college_id='002',name='Other college')
        self.student_account.college=other; self.student_account.save()
        with self.assertRaises(PermissionDenied): self.version()
        self.assertNotIn('college_001_assignment',connections['default'].introspection.table_names())
        self.assertIn('college_001_assignment',connections['college_001'].introspection.table_names())

    def test_router(self):
        from config.database_router import CollegeDatabaseRouter
        from django.contrib.auth.models import User
        router=CollegeDatabaseRouter()
        self.assertEqual(router.db_for_read(Assignment),'college_001'); self.assertEqual(router.db_for_write(Assignment),'college_001')
        self.assertFalse(router.allow_migrate('default','college_001')); self.assertFalse(router.allow_relation(self.a,User()))

    def test_private_discussion_visibility(self):
        self.a.discussion_mode='private'; s.save_assignment(self.a,self.faculty); other=self.student2()
        s.post_message(self.a,self.student_account,'My private question')
        self.assertEqual(s.discussion_messages(self.a,other.account).count(),0)
        self.assertEqual(s.discussion_messages(self.a,self.faculty).count(),1)
        s.post_message(self.a,self.faculty,'Private reply',self.profile)
        self.assertEqual(s.discussion_messages(self.a,self.student_account).count(),2)

    def test_disabled_and_class_discussion(self):
        with self.assertRaises(ValidationError): s.post_message(self.a,self.student_account,'Question')
        self.a.discussion_mode='class'; s.save_assignment(self.a,self.faculty); other=self.student2()
        s.post_message(self.a,self.student_account,'Class question')
        self.assertEqual(s.discussion_messages(self.a,other.account).count(),1)

    def test_analytics_actual_data(self):
        self.student2(); v=self.version(); data=s.analytics(self.a,self.faculty)
        self.assertEqual((data['total'],data['submitted'],data['pending_submission'],data['pending_evaluation']),(2,1,1,1))
        s.evaluate(v.pk,self.faculty,marks=10,feedback='Done'); s.publish(self.a.pk,self.faculty,confirmation='PUBLISH')
        self.assertEqual(s.analytics(self.a,self.faculty)['published'],1)

    def test_faculty_pages_and_exports(self):
        v=self.version(); self.login(self.faculty)
        for name,kwargs in [('assignments',{}),('assignment_create',{}),('assignment_edit',{'pk':self.a.pk}),('assignment_detail',{'pk':self.a.pk}),('assignment_grading',{'pk':self.a.pk,'version_id':v.pk}),('assignment_publish',{'pk':self.a.pk}),('assignment_reports',{'pk':self.a.pk})]:
            with self.subTest(name=name): self.assertEqual(self.client.get(self.url(name,**kwargs)).status_code,200)
        for kind in ('pdf','xlsx'):
            response=self.client.get(self.url('assignment_reports',pk=self.a.pk),{'export':kind}); self.assertEqual(response.status_code,200)
            data=b''.join(response.streaming_content); self.assertTrue(data.startswith(b'%PDF' if kind=='pdf' else b'PK')); response.close()

    def test_student_pages_and_faculty_denial(self):
        self.login(self.student_account)
        for name in ('assignments','assignment_detail'):
            response=self.client.get(self.url(name,**({'pk':self.a.pk} if name=='assignment_detail' else {}))); self.assertEqual(response.status_code,200)
        self.assertEqual(self.client.get(self.url('assignment_edit',pk=self.a.pk)).status_code,403)
        self.assertEqual(self.client.get(self.url('assignment_reports',pk=self.a.pk)).status_code,403)

    def test_post_submit_receipt_ui(self):
        self.login(self.student_account)
        response=self.client.post(self.url('assignment_submit',pk=self.a.pk),{'text':'Final work','confirm':'yes'},follow=True)
        self.assertContains(response,'Receipt'); self.assertEqual(AssignmentVersion.objects.count(),1)

    def test_course_progress_assignment_integration(self):
        self.version(); self.login(self.student_account)
        response=self.client.get(self.url('student_courses'))
        self.assertEqual(response.status_code,200); self.assertGreater(response.context['courses'][0]['progress_percent'],0)

    def test_configuration_lock_after_submission(self):
        self.version(); self.a.maximum_marks=30
        with self.assertRaises(ValidationError): s.save_assignment(self.a,self.faculty)

    def test_two_and_three_resubmission_limits(self):
        for limit in (2,3):
            self.a.resubmission_limit=limit
            # Each configuration is tested on its own assignment.
            self.a.pk=None; self.a.title=f'Limit {limit}'; s.save_assignment(self.a,self.faculty)
            v=self.version()
            for number in range(2,limit+2):
                s.authorize_resubmission(v.submission_id,self.faculty,'Next revision'); v=self.version(str(number))
            with self.assertRaises(ValidationError): s.authorize_resubmission(v.submission_id,self.faculty,'Too many')

    def test_group_capacity_and_student_cannot_edit_other_membership(self):
        g=self.group(); self.a.max_group_size=1; s.save_assignment(self.a,self.faculty)
        s.change_membership(g.pk,self.profile,self.student_account); other=self.student2()
        with self.assertRaises(ValidationError): s.change_membership(g.pk,other,other.account)
        with self.assertRaises(PermissionDenied): s.change_membership(g.pk,self.profile,other.account,leave=True)

    def test_signed_publication_preview(self):
        v=self.version(); s.evaluate(v.pk,self.faculty,marks=15,feedback='Reviewed')
        self.login(self.faculty); url=self.url('assignment_publish',pk=self.a.pk)
        response=self.client.get(url); token=response.context['preview_token']
        s.evaluate(v.pk,self.faculty,marks=16,feedback='Changed')
        response=self.client.post(url,{'confirmation':'PUBLISH','preview_token':token})
        self.assertContains(response,'Results changed'); self.assertFalse(AssignmentResult.objects.exists())
        response=self.client.get(url); token=response.context['preview_token']
        response=self.client.post(url,{'confirmation':'PUBLISH','preview_token':token})
        self.assertEqual(response.status_code,302); self.assertEqual(AssignmentResult.objects.get().marks,16)

    def test_private_storage_has_no_public_url(self):
        from ..assignments.models import private_storage
        with self.assertRaises(ValueError): private_storage().url('anything.txt')

    def test_archived_receipt_remains_visible(self):
        v=self.version(); self.a.status='archived'; s.save_assignment(self.a,self.faculty)
        self.login(self.student_account)
        response=self.client.get(self.url('assignment_detail',pk=self.a.pk))
        self.assertContains(response,str(v.receipt))
        with self.assertRaises(ValidationError): s.save_draft(self.a.pk,self.profile,'Closed')

    def test_foreign_faculty_http_denial(self):
        other=self.make_account('faculty','EMP-X','Other faculty'); self.login(other)
        self.assertEqual(self.client.get(self.url('assignment_detail',pk=self.a.pk)).status_code,403)
        self.assertEqual(self.client.get(self.url('assignment_publish',pk=self.a.pk)).status_code,403)

    def test_csrf_is_enforced(self):
        from django.test import Client
        client=Client(enforce_csrf_checks=True); session=client.session
        session['college_001_account_id']=self.student_account.pk; session['college_001_role']='student'; session.save()
        response=client.post(self.url('assignment_autosave',pk=self.a.pk),{'text':'No token'})
        self.assertEqual(response.status_code,403)

    def test_faculty_creation_form(self):
        data={'offering':self.offering.pk,'unit':self.unit.pk,'topic':self.topic.pk,'title':'Created through UI','instructions_url':self.a.instructions_url,'reference_urls':'https://drive.google.com/file/d/ref/view','maximum_marks':'20','deadline':(timezone.localtime()+timedelta(days=3)).strftime('%Y-%m-%dT%H:%M'),'status':'published','submission_type':'both','permitted_extensions':'pdf, docx','max_file_bytes':10240,'max_files':2,'group_mode':'individual','min_group_size':1,'max_group_size':5,'resubmission_limit':1,'discussion_mode':'class','completion_rule':'result','criteria':'Analysis | 12\nPresentation | 8'}
        form=AssignmentForm(data,actor=self.faculty)
        self.assertTrue(form.is_valid(),form.errors)
        self.login(self.faculty)
        response=self.client.post(self.url('assignment_create'),data)
        self.assertEqual(response.status_code,302)
        created=Assignment.objects.get(title='Created through UI')
        self.assertEqual(created.permitted_extensions,['pdf','docx']); self.assertEqual(len(created.criteria),2)

    def test_failed_file_submission_preserves_text_draft(self):
        self.a.submission_type='both'; self.a.permitted_extensions=['pdf']; s.save_assignment(self.a,self.faculty)
        self.login(self.student_account)
        response=self.client.post(self.url('assignment_submit',pk=self.a.pk),{'text':'Keep my work','confirm':'yes','files':SimpleUploadedFile('bad.pdf',b'Invalid PDF')})
        self.assertEqual(response.status_code,302); self.assertEqual(AssignmentSubmission.objects.get().draft_text,'Keep my work')

    def test_service_rejects_ownership_takeover(self):
        other=self.make_account('faculty','EMP-X','Other faculty')
        from ..models import FacultyCourseAssignment
        FacultyCourseAssignment.objects.create(offering=self.offering,faculty=other,assigned_by=self.faculty)
        self.a.owner=other
        with self.assertRaises(PermissionDenied): s.save_assignment(self.a,other)
