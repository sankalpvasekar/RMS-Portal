import io
from copy import deepcopy
from datetime import timedelta, time
from decimal import Decimal
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import connections, transaction, IntegrityError
from django.test import TestCase, Client
from django.urls import reverse
from django.utils import timezone
from ..models import (College, CollegeAccount, Department, CourseOffering, CourseEnrollment, StudentProfile, Division, FacultyCourseAssignment, QuizAttempt, QuizResult, Assignment, GradebookPolicy, GradePolicyAudit, GradeCalculationAudit, AttendanceSession, AttendanceRecord, AttendanceAudit, AttendancePolicyAudit, LiveClass, LiveClassVisit, LiveClassNotification, LiveClassAudit)
from ..gradebook import services as grades
from ..attendance import services as attendance
from ..live_classes import services as live
from ..assignments import services as assignments
from ..quizzes.services import publish_results
from ..services.course_access import course_access, visible_offerings
from . import test_quizzes as fixtures


class LearningFixture:
    databases={'default','college_001'}
    make_account=fixtures.QuizSystemTests.make_account
    make_question=fixtures.QuizSystemTests.make_question
    make_quiz=fixtures.QuizSystemTests.make_quiz

    def setUp(self):
        fixtures.QuizSystemTests.setUp(self)

    def login(self,actor):
        session=self.client.session; session['college_001_account_id']=actor.pk; session['college_001_role']=actor.role; session.save()

    def url(self,name,**kwargs):
        return reverse('college_001:'+name,kwargs=kwargs)

    def student2(self,division=None):
        account=self.make_account('student','ENR-2','Second student')
        student=StudentProfile.objects.create(account=account,department=self.department,program_class=self.program_class,academic_year=self.year,division=division or self.division)
        CourseEnrollment.objects.create(offering=self.offering,student_id=account.pk,student_profile=student)
        return student

    def staff(self,role='hod',department=None):
        actor=self.make_account(role,'STAFF-'+str(CollegeAccount.objects.count()),role.title())
        if department:
            actor.department=department; actor.save()
        return actor

    def quiz_result(self,marks=8,possible=10):
        QuizAttempt.objects.create(quiz=self.quiz,student=self.profile,attempt_number=1,state='submitted',expires_at=timezone.now(),submitted_at=timezone.now(),earned_points=marks,possible_points=possible,evaluation_complete=True)
        return publish_results(self.quiz.pk,self.faculty,self.college,confirmation='PUBLISH')[0]

    def assignment_result(self,marks=12):
        a=Assignment(college=self.college,owner=self.faculty,offering=self.offering,unit=self.unit,topic=self.topic,title='Published task',instructions_url='https://drive.google.com/file/d/instructions/view',maximum_marks=20,deadline=timezone.now()+timedelta(days=2),status='published')
        assignments.save_assignment(a,self.faculty)
        v=assignments.submit(a.pk,self.profile,'Original written analysis',confirmed=True)
        assignments.evaluate(v.pk,self.faculty,marks=marks,feedback='Published feedback')
        assignments.publish(a.pk,self.faculty,confirmation='PUBLISH')
        return a.results.get()

    def session(self,division=None,day=1):
        return attendance.create_session(self.offering.pk,self.faculty,date=timezone.localdate()-timedelta(days=day),start_time=time(10),end_time=time(11),topic='Course discussion',division=division)

    def completed_session(self,status='present',day=1):
        session=self.session(day=day)
        attendance.mark(session.pk,self.faculty,{self.profile.pk:status},'Initial attendance')
        attendance.transition(session.pk,self.faculty,'completed','Register verified')
        return session

    def live_class(self,**overrides):
        values={'offering':self.offering,'owner':self.faculty,'title':'Live programming','topic':'Functions','starts_at':timezone.now()+timedelta(hours=2),'ends_at':timezone.now()+timedelta(hours=3),'meeting_url':'https://meet.google.com/abc-defg-hij','announcement':'Prepare your questions'}
        values.update(overrides)
        return live.save_live_class(LiveClass(**values),self.faculty,'New live class')


class GradebookTests(LearningFixture,TestCase):
    def test_combines_published_sources(self):
        self.quiz_result(); self.assignment_result()
        result=grades.calculate(self.offering,self.faculty,self.profile)
        self.assertEqual(result['percentage'],'70.00'); self.assertEqual(result['coverage'],'100'); self.assertEqual(result['published'],2)

    def test_weighted_categories(self):
        self.quiz_result(); self.assignment_result()
        categories=deepcopy(grades.DEFAULT_CATEGORIES); categories[0]['weight']='25'; categories[1]['weight']='75'
        grades.configure(self.offering.pk,self.faculty,categories,'Adjust balance')
        self.assertEqual(grades.calculate(self.offering,self.faculty,self.profile)['percentage'],'65.00'); self.assertEqual(GradePolicyAudit.objects.count(),1)

    def test_no_results_and_partial_coverage(self):
        self.assertIsNone(grades.calculate(self.offering,self.student_account,self.profile)['percentage'])
        self.quiz_result(); result=grades.calculate(self.offering,self.student_account,self.profile)
        self.assertEqual(result['percentage'],'80.00'); self.assertEqual(result['coverage'],'50')

    def test_unpublished_quiz_excluded(self):
        QuizAttempt.objects.create(quiz=self.quiz,student=self.profile,attempt_number=1,state='submitted',expires_at=timezone.now(),earned_points=9,possible_points=10,evaluation_complete=True)
        data=grades.calculate(self.offering,self.student_account,self.profile)
        self.assertIsNone(data['percentage']); self.assertIsNone(data['assessments'][0]['earned'])

    def test_unpublished_assignment_excluded(self):
        result=self.assignment_result(); other=self.student2()
        v=assignments.submit(result.assignment_id,other,'Student two',confirmed=True)
        assignments.evaluate(v.pk,self.faculty,marks=19,feedback='Private feedback')
        data=grades.calculate(self.offering,other.account,other)
        row=next(r for r in data['assessments'] if r['source']=='assignment')
        self.assertIsNone(row['earned']); self.assertEqual(row['feedback'],'')

    def test_highest_published_selection(self):
        for number,marks in ((1,9),(2,5)):
            QuizAttempt.objects.create(quiz=self.quiz,student=self.profile,attempt_number=number,state='submitted',expires_at=timezone.now(),earned_points=marks,possible_points=10,evaluation_complete=True)
        result=publish_results(self.quiz.pk,self.faculty,self.college,confirmation='PUBLISH')[0]
        self.assertEqual(result.attempt.attempt_number,1); self.assertEqual(grades.calculate(self.offering,self.faculty,self.profile)['percentage'],'90.00')

    def test_latest_published_selection(self):
        self.quiz.score_mode='latest'; self.quiz.save()
        for number,marks in ((1,9),(2,5)):
            QuizAttempt.objects.create(quiz=self.quiz,student=self.profile,attempt_number=number,state='submitted',expires_at=timezone.now(),earned_points=marks,possible_points=10,evaluation_complete=True)
        result=publish_results(self.quiz.pk,self.faculty,self.college,confirmation='PUBLISH')[0]
        self.assertEqual(result.attempt.attempt_number,2); self.assertEqual(grades.calculate(self.offering,self.faculty,self.profile)['percentage'],'50.00')

    def test_hidden_scores_not_in_student_aggregate(self):
        self.quiz.review_visibility='hidden'; self.quiz.save(); self.quiz_result()
        self.assertIsNone(grades.calculate(self.offering,self.student_account,self.profile)['percentage'])
        self.assertEqual(grades.calculate(self.offering,self.faculty,self.profile)['percentage'],'80.00')

    def test_weight_validation(self):
        for value in ('99','-1','NaN','Infinity','50.123'):
            rows=deepcopy(grades.DEFAULT_CATEGORIES); rows[0]['weight']=value
            with self.subTest(value=value):
                with self.assertRaises(ValidationError): grades.configure(self.offering.pk,self.faculty,rows,'Invalid')
        self.assertFalse(GradePolicyAudit.objects.exists())

    def test_reason_and_stale_revision(self):
        with self.assertRaises(ValidationError): grades.configure(self.offering.pk,self.faculty,grades.DEFAULT_CATEGORIES,'')
        rows=deepcopy(grades.DEFAULT_CATEGORIES); rows[0]['weight']=20; rows[1]['weight']=80
        grades.configure(self.offering.pk,self.faculty,rows,'First',expected_revision=0)
        with self.assertRaises(ValidationError): grades.configure(self.offering.pk,self.faculty,grades.DEFAULT_CATEGORIES,'Stale',expected_revision=0)

    def test_custom_categories(self):
        self.quiz_result(); self.assignment_result()
        rows=[{'name':'Main quiz','source':'quiz','assessment_ids':[self.quiz.pk],'weight':60},{'name':'Other quizzes','source':'quiz','assessment_ids':[],'weight':0},{'name':'Coursework','source':'assignment','assessment_ids':[],'weight':40}]
        grades.configure(self.offering.pk,self.faculty,rows,'Custom')
        self.assertEqual(grades.calculate(self.offering,self.faculty,self.profile)['percentage'],'72.00')

    def test_invalid_category_ids_and_duplicate_names(self):
        rows=deepcopy(grades.DEFAULT_CATEGORIES); rows[0]['assessment_ids']=[999999]
        with self.assertRaises(ValidationError): grades.configure(self.offering.pk,self.faculty,rows,'Invalid')
        rows=deepcopy(grades.DEFAULT_CATEGORIES); rows[1]['name']='Quizzes'
        with self.assertRaises(ValidationError): grades.configure(self.offering.pk,self.faculty,rows,'Invalid')

    def test_recalculation_deduplication_refresh_and_source_lock(self):
        q=self.quiz_result()
        self.assertEqual(grades.recalculate(self.offering.pk,self.faculty),1); self.assertEqual(grades.recalculate(self.offering.pk,self.faculty),0)
        a=self.assignment_result(); self.assertEqual(grades.recalculate(self.offering.pk,self.faculty),1)
        q.refresh_from_db(); a.refresh_from_db(); self.assertEqual(q.earned_points,8); self.assertEqual(a.marks,12)
        with self.assertRaises(ValidationError): q.earned_points=0; q.save()
        with self.assertRaises(ValidationError): a.feedback='Changed'; a.save()

    def test_immutable_audits_raw_sql(self):
        self.quiz_result(); grades.recalculate(self.offering.pk,self.faculty); audit=GradeCalculationAudit.objects.get()
        with self.assertRaises(ValidationError): audit.save()
        with self.assertRaises(ValidationError): GradeCalculationAudit.objects.all().delete()
        with self.assertRaises(IntegrityError):
            with transaction.atomic(using='college_001'):
                with connections['college_001'].cursor() as cursor: cursor.execute('DELETE FROM college_001_gradecalculationaudit WHERE id=%s',[audit.pk])

    def test_trends_distribution_and_missing(self):
        self.quiz_result(); self.assignment_result(); self.student2()
        result=grades.calculate(self.offering,self.faculty,self.profile)
        self.assertEqual(len(result['trend']),2); self.assertEqual(result['trend'][-1]['percentage'],'70.00')
        self.assertEqual(sum(b['count'] for b in grades.summary(self.offering,self.faculty)['distribution']),1)
        self.quiz.ends_at=timezone.now()-timedelta(minutes=1); self.quiz.save()
        other=StudentProfile.objects.get(account__enrollment_number='ENR-2')
        self.assertEqual(grades.calculate(self.offering,other.account,other)['missing'],1)

    def test_student_peer_and_enrollment_denial(self):
        other=self.student2()
        with self.assertRaises(PermissionDenied): grades.calculate(self.offering,self.student_account,other)
        self.login(self.student_account)
        self.assertEqual(self.client.get(self.url('gradebook_student',offering_id=self.offering.pk,student_id=other.pk)).status_code,403)
        CourseEnrollment.objects.filter(offering=self.offering).update(is_active=False)
        with self.assertRaises(PermissionDenied): grades.calculate(self.offering,self.student_account,self.profile)

    def test_faculty_and_department_scope(self):
        other=self.staff('faculty')
        with self.assertRaises(PermissionDenied): grades.configure(self.offering.pk,other,grades.DEFAULT_CATEGORIES,'No')
        own_hod=self.staff(); admin=self.staff('admin')
        self.assertEqual(grades.summary(self.offering,own_hod)['students'],1)
        department=Department.objects.create(college=self.college,code='OTHER',name='Other'); other_hod=self.staff(department=department)
        with self.assertRaises(PermissionDenied): grades.summary(self.offering,other_hod)
        self.assertEqual(grades.summary(self.offering,admin)['students'],1)
        with self.assertRaises(PermissionDenied): grades.configure(self.offering.pk,admin,grades.DEFAULT_CATEGORIES,'Read only')

    def test_cross_college_routing(self):
        college=College.objects.create(college_id='002',name='Other'); actor=self.staff('admin'); actor.college=college; actor.save()
        with self.assertRaises(PermissionDenied): grades.summary(self.offering,actor)
        self.assertNotIn('college_001_gradebookpolicy',connections['default'].introspection.table_names())
        from config.database_router import CollegeDatabaseRouter
        self.assertEqual(CollegeDatabaseRouter().db_for_write(GradebookPolicy),'college_001')

    def test_pages_filters_and_form(self):
        self.quiz_result(); self.login(self.faculty)
        response=self.client.get(self.url('gradebook'),{'academic_year':self.year.pk,'semester':self.semester.pk,'program_class':self.program_class.pk,'division':self.division.pk})
        self.assertEqual(response.status_code,200); self.assertEqual(response.context['total'],1)
        self.assertEqual(self.client.get(self.url('gradebook'),{'academic_year':'bad'}).status_code,400)
        for name,kwargs in (('gradebook_categories',{'offering_id':self.offering.pk}),('gradebook_student',{'offering_id':self.offering.pk,'student_id':self.profile.pk})):
            self.assertEqual(self.client.get(self.url(name,**kwargs)).status_code,200)
        response=self.client.post(self.url('gradebook_categories',offering_id=self.offering.pk),{'categories':'Quizzes | 30 | quiz |\nAssignments | 70 | assignment |','reason':'New balance','revision':0})
        self.assertEqual(response.status_code,302); self.assertEqual(GradePolicyAudit.objects.count(),1)
        self.assertEqual(self.client.post(self.url('gradebook_recalculate',offering_id=self.offering.pk)).status_code,302)

    def test_exports_personal_scope(self):
        self.quiz_result(); self.student2(); self.login(self.student_account)
        for kind in ('xlsx','pdf'):
            response=self.client.get(self.url('gradebook'),{'export':kind}); self.assertEqual(response.status_code,200)
            data=b''.join(response.streaming_content); response.close(); self.assertTrue(data.startswith(b'PK' if kind=='xlsx' else b'%PDF'))
            if kind=='xlsx':
                from openpyxl import load_workbook
                book=load_workbook(io.BytesIO(data)); self.assertEqual(book.active.max_row,2); book.close()


class AttendanceTests(LearningFixture,TestCase):
    def test_create_roster_and_audit(self):
        self.student2(); session=self.session()
        self.assertEqual(session.records.count(),2); self.assertEqual(AttendanceAudit.objects.get().action,'created')

    def test_duplicates_overlaps_and_invalid_times(self):
        self.session()
        with self.assertRaises(ValidationError): self.session()
        with self.assertRaises(ValidationError): attendance.create_session(self.offering.pk,self.faculty,date=timezone.localdate()-timedelta(days=1),start_time=time(10,30),end_time=time(11,30),topic='Overlap')
        with self.assertRaises(ValidationError): attendance.create_session(self.offering.pk,self.faculty,date=timezone.localdate(),start_time=time(11),end_time=time(10),topic='Invalid')

    def test_division_roster_and_access(self):
        division=Division.objects.create(college=self.college,program_class=self.program_class,academic_year=self.year,name='B')
        other=self.student2(division); session=self.session(self.division)
        self.assertEqual(list(session.records.values_list('student_id',flat=True)),[self.profile.pk])
        with self.assertRaises(PermissionDenied): attendance.session_access(session,other.account)
        second=self.session(division); self.assertNotEqual(session.pk,second.pk)

    def test_whole_class_blocks_division_overlap(self):
        self.session()
        with self.assertRaises(ValidationError): self.session(self.division)

    def test_bulk_corrections_audit(self):
        other=self.student2(); session=self.session()
        attendance.mark(session.pk,self.faculty,{self.profile.pk:'present',other.pk:'absent'},'Initial bulk register')
        attendance.mark(session.pk,self.faculty,{other.pk:'late'},'Arrived late')
        audit=AttendanceAudit.objects.get(action='corrected')
        self.assertEqual(audit.before,{'status':'absent'}); self.assertEqual(audit.after,{'status':'late'})

    def test_percentages_present_late_excused(self):
        for day,status in enumerate(('present','absent','late','excused'),1): self.completed_session(status,day)
        result=attendance.student_summary(self.offering,self.student_account,self.profile)
        self.assertEqual(result['percentage'],Decimal('66.67')); self.assertEqual(result['counted'],3); self.assertEqual(result['excused'],1); self.assertTrue(result['shortage'])

    def test_open_unmarked_excluded(self):
        self.session(); result=attendance.student_summary(self.offering,self.student_account,self.profile)
        self.assertIsNone(result['percentage']); self.assertEqual(result['unmarked'],1); self.assertFalse(result['shortage'])

    def test_completion_requires_full_past_register(self):
        session=self.session()
        with self.assertRaises(ValidationError): attendance.transition(session.pk,self.faculty,'completed','Incomplete')
        future=self.session(day=-1)
        with self.assertRaises(ValidationError): attendance.mark(future.pk,self.faculty,{self.profile.pk:'present'},'Future')
        with self.assertRaises(ValidationError): attendance.transition(future.pk,self.faculty,'completed','Future')

    def test_reason_invalid_status_and_batch_atomicity(self):
        session=self.session()
        for statuses,reason in (({self.profile.pk:'present'},''),({self.profile.pk:'present',9999:'absent'},'Invalid member'),({self.profile.pk:'invalid'},'Invalid status')):
            with self.assertRaises(ValidationError): attendance.mark(session.pk,self.faculty,statuses,reason)
        self.assertEqual(session.records.get().status,''); self.assertEqual(AttendanceAudit.objects.count(),1)

    def test_stale_revision(self):
        session=self.session(); attendance.mark(session.pk,self.faculty,{self.profile.pk:'present'},'Initial',expected_revision=1)
        with self.assertRaises(ValidationError): attendance.mark(session.pk,self.faculty,{self.profile.pk:'absent'},'Stale',expected_revision=1)

    def test_completed_correction_and_cancellation(self):
        session=self.completed_session('absent')
        attendance.mark(session.pk,self.faculty,{self.profile.pk:'present'},'Correct mistaken absence')
        self.assertEqual(attendance.student_summary(self.offering,self.student_account,self.profile)['percentage'],100)
        attendance.transition(session.pk,self.faculty,'cancelled','Cancelled class')
        self.assertIsNone(attendance.student_summary(self.offering,self.student_account,self.profile)['percentage'])
        with self.assertRaises(ValidationError): attendance.mark(session.pk,self.faculty,{self.profile.pk:'present'},'No')

    def test_threshold_and_audit(self):
        self.completed_session('present'); self.completed_session('absent',2)
        attendance.configure_threshold(self.offering.pk,self.faculty,50,'Set threshold')
        self.assertFalse(attendance.student_summary(self.offering,self.student_account,self.profile)['shortage'])
        self.assertEqual(AttendancePolicyAudit.objects.get().old_threshold,75)
        for value in (-1,101,'NaN'):
            with self.assertRaises(ValidationError): attendance.configure_threshold(self.offering.pk,self.faculty,value,'Invalid')

    def test_immutable_audits_and_database_guard(self):
        self.session(); audit=AttendanceAudit.objects.get()
        with self.assertRaises(ValidationError): audit.save()
        with self.assertRaises(ValidationError): AttendanceAudit.objects.all().delete()
        with self.assertRaises(IntegrityError):
            with transaction.atomic(using='college_001'):
                with connections['college_001'].cursor() as cursor: cursor.execute('UPDATE college_001_attendanceaudit SET reason=%s WHERE id=%s',['Bypass',audit.pk])

    def test_write_authorization(self):
        session=self.session()
        for actor in (self.student_account,self.staff('faculty'),self.staff('admin')):
            with self.assertRaises(PermissionDenied): attendance.mark(session.pk,actor,{self.profile.pk:'present'},'Unauthorized')

    def test_department_and_cross_college(self):
        self.completed_session(); self.assertEqual(attendance.summary(self.offering,self.staff())['percentage'],100)
        dept=Department.objects.create(college=self.college,code='OTHER',name='Other'); hod=self.staff(department=dept)
        with self.assertRaises(PermissionDenied): attendance.summary(self.offering,hod)
        college=College.objects.create(college_id='002',name='Other'); self.faculty.college=college; self.faculty.save()
        with self.assertRaises(PermissionDenied): attendance.summary(self.offering,self.faculty)
        self.assertNotIn('college_001_attendancesession',connections['default'].introspection.table_names())

    def test_revoked_enrollment_denial(self):
        session=self.session(); CourseEnrollment.objects.filter(offering=self.offering).update(is_active=False)
        with self.assertRaises(PermissionDenied): attendance.session_access(session,self.student_account)

    def test_pages_calendar_filters_exports(self):
        session=self.completed_session(); self.login(self.faculty)
        for name,kwargs in (('attendance',{}),('attendance_register',{'pk':session.pk}),('attendance_create',{'offering_id':self.offering.pk}),('attendance_policy',{'offering_id':self.offering.pk})):
            with self.subTest(name=name): self.assertEqual(self.client.get(self.url(name,**kwargs)).status_code,200)
        self.assertEqual(self.client.get(self.url('attendance'),{'month':'bad'}).status_code,400)
        self.assertEqual(self.client.get(self.url('attendance'),{'division':self.division.pk}).status_code,200)
        for kind in ('xlsx','pdf'):
            response=self.client.get(self.url('attendance'),{'export':kind}); data=b''.join(response.streaming_content); response.close(); self.assertTrue(data.startswith(b'PK' if kind=='xlsx' else b'%PDF'))

    def test_student_register_is_personal(self):
        self.student2(); session=self.session(); self.login(self.student_account)
        response=self.client.get(self.url('attendance_register',pk=session.pk))
        self.assertEqual(len(response.context['records']),1); self.assertNotContains(response,'Second student')
        self.assertEqual(self.client.post(self.url('attendance_register',pk=session.pk),{'action':'mark'}).status_code,403)

    def test_form_and_bulk_post(self):
        self.login(self.faculty)
        response=self.client.post(self.url('attendance_create',offering_id=self.offering.pk),{'date':str(timezone.localdate()-timedelta(days=1)),'start_time':'10:00','end_time':'11:00','topic':'Lab','division':''})
        self.assertEqual(response.status_code,302); session=AttendanceSession.objects.get()
        response=self.client.post(self.url('attendance_register',pk=session.pk),{'bulk':'present','revision':1,'reason':'Initial register','action':'mark'})
        self.assertEqual(response.status_code,302); self.assertEqual(session.records.get().status,'present')


class LiveClassTests(LearningFixture,TestCase):
    def test_create_notifications_and_audit(self):
        obj=self.live_class(); self.assertEqual(LiveClassNotification.objects.get().student_id,self.profile.pk); self.assertEqual(LiveClassAudit.objects.get().after['title'],obj.title)

    def test_meeting_link_allowlist(self):
        for url in ('https://meet.google.com/abc-defg-hij','https://teams.microsoft.com/l/meetup-join/123','https://teams.live.com/meet/123','https://org.zoom.us/j/123456'): live.validate_meeting_url(url)
        for url in ('http://meet.google.com/abc','https://meet.google.com.evil.test/abc','https://zoom.us.evil.test/j/123','javascript:alert(1)','https://user:pass@zoom.us/j/123','https://zoom.us:444/j/123'):
            with self.subTest(url=url):
                with self.assertRaises(ValidationError): live.validate_meeting_url(url)

    def test_overlap_rejected(self):
        self.live_class()
        with self.assertRaises(ValidationError): self.live_class()

    def test_reminders_deduplicated(self):
        obj=self.live_class(); self.assertEqual(live.send_reminders(),1); self.assertEqual(live.send_reminders(),0); self.assertEqual(live.send_reminders(obj.starts_at-timedelta(minutes=30)),1)

    def test_join_window_and_visit_no_automatic_attendance(self):
        obj=self.live_class()
        with self.assertRaises(ValidationError): live.join(obj.pk,self.student_account)
        LiveClass.objects.filter(pk=obj.pk).update(starts_at=timezone.now()-timedelta(minutes=5))
        self.assertEqual(live.join(obj.pk,self.student_account),obj.meeting_url)
        live.join(obj.pk,self.student_account); self.assertEqual(LiveClassVisit.objects.count(),1); self.assertEqual(AttendanceRecord.objects.count(),0)

    def test_division_and_faculty_access(self):
        division=Division.objects.create(college=self.college,program_class=self.program_class,academic_year=self.year,name='B'); other=self.student2(division); obj=self.live_class(division=self.division)
        with self.assertRaises(PermissionDenied): live.access(obj,other.account)
        with self.assertRaises(PermissionDenied): live.access(obj,self.staff('faculty'),write=True)
        with self.assertRaises(PermissionDenied): live.save_live_class(LiveClass(offering=self.offering,owner=self.student_account),self.student_account,'No')

    def test_edit_reason_revision_completion_recording(self):
        obj=self.live_class(); obj.announcement='Updated'
        with self.assertRaises(ValidationError): live.save_live_class(obj,self.faculty,'')
        live.save_live_class(obj,self.faculty,'Update',expected_revision=1)
        with self.assertRaises(ValidationError): live.save_live_class(obj,self.faculty,'Stale',expected_revision=1)
        obj.status='completed'
        with self.assertRaises(ValidationError): live.save_live_class(obj,self.faculty,'Not ended')
        LiveClass.objects.filter(pk=obj.pk).update(starts_at=timezone.now()-timedelta(hours=2),ends_at=timezone.now()-timedelta(hours=1))
        obj.refresh_from_db(); obj.status='completed'; obj.recording_url='https://drive.google.com/file/d/recording/view'; live.save_live_class(obj,self.faculty,'Finished')
        self.login(self.student_account); self.assertEqual(self.client.get(self.url('live_class_recording',pk=obj.pk)).status_code,302)
        obj.status='scheduled'
        with self.assertRaises(ValidationError): live.save_live_class(obj,self.faculty,'Reopen')

    def test_recording_validation_and_cancellation(self):
        obj=self.live_class(); obj.recording_url='https://example.com/recording'
        with self.assertRaises(ValidationError): live.save_live_class(obj,self.faculty,'Bad recording')
        obj.recording_url=''; obj.status='cancelled'; live.save_live_class(obj,self.faculty,'Cancelled')
        self.assertEqual(live.send_reminders(),0)
        with self.assertRaises(ValidationError): live.join(obj.pk,self.student_account)
        self.login(self.student_account); self.assertEqual(self.client.get(self.url('live_class_recording',pk=obj.pk)).status_code,404)

    def test_pages_and_personal_schedule(self):
        obj=self.live_class(); self.login(self.faculty)
        for name,kwargs in (('live_classes',{}),('live_class_create',{'offering_id':self.offering.pk}),('live_class_manage',{'offering_id':self.offering.pk,'pk':obj.pk})):
            self.assertEqual(self.client.get(self.url(name,**kwargs)).status_code,200)
        self.login(self.student_account); self.assertContains(self.client.get(self.url('live_classes')),obj.title)
        self.assertEqual(self.client.get(self.url('live_class_manage',offering_id=self.offering.pk,pk=obj.pk)).status_code,403)

    def test_create_form(self):
        self.login(self.faculty); start=timezone.localtime()+timedelta(days=1)
        response=self.client.post(self.url('live_class_create',offering_id=self.offering.pk),{'title':'Scheduled lab','topic':'Functions','starts_at':start.strftime('%Y-%m-%dT%H:%M'),'ends_at':(start+timedelta(hours=1)).strftime('%Y-%m-%dT%H:%M'),'meeting_url':'https://meet.google.com/abc-defg-hij','announcement':'Welcome','status':'scheduled','reason':'New lab','revision':0})
        self.assertEqual(response.status_code,302); self.assertEqual(LiveClass.objects.count(),1)

    def test_department_cross_college_and_enrollment(self):
        obj=self.live_class(); dept=Department.objects.create(college=self.college,code='OTHER',name='Other'); hod=self.staff(department=dept)
        with self.assertRaises(PermissionDenied): live.access(obj,hod)
        college=College.objects.create(college_id='002',name='Other'); actor=self.staff('admin'); actor.college=college; actor.save()
        with self.assertRaises(PermissionDenied): live.access(obj,actor)
        CourseEnrollment.objects.filter(offering=self.offering).update(is_active=False)
        with self.assertRaises(PermissionDenied): live.access(obj,self.student_account)

    def test_csrf_and_post_only_join(self):
        obj=self.live_class(); client=Client(enforce_csrf_checks=True); session=client.session
        session['college_001_account_id']=self.student_account.pk; session['college_001_role']='student'; session.save()
        self.assertEqual(client.post(self.url('live_class_join',pk=obj.pk)).status_code,403)
        self.login(self.student_account); self.assertEqual(self.client.get(self.url('live_class_join',pk=obj.pk)).status_code,405)


class AdditionalSecurityTests(LearningFixture,TestCase):
    def test_secure_export_denies_foreign_department_detail(self):
        self.quiz_result(); dept=Department.objects.create(college=self.college,code='OTHER',name='Other'); hod=self.staff(department=dept); self.login(hod)
        for kind in ('xlsx','pdf'):
            response=self.client.get(self.url('gradebook_student',offering_id=self.offering.pk,student_id=self.profile.pk),{'export':kind})
            self.assertEqual(response.status_code,403)
        response=self.client.get(self.url('gradebook')); self.assertEqual(response.context['total'],0)
        response=self.client.get(self.url('attendance')); self.assertEqual(len(response.context['rows']),0)

    def test_secure_export_student_cannot_select_peer(self):
        other=self.student2(); self.login(self.student_account)
        for kind in ('xlsx','pdf'):
            self.assertEqual(self.client.get(self.url('gradebook_student',offering_id=self.offering.pk,student_id=other.pk),{'export':kind}).status_code,403)

    def test_excel_user_text_is_not_formula(self):
        self.student_account.full_name='=HYPERLINK("evil")'; self.student_account.save(); self.login(self.faculty)
        response=self.client.get(self.url('gradebook'),{'export':'xlsx'}); data=b''.join(response.streaming_content); response.close()
        from openpyxl import load_workbook
        book=load_workbook(io.BytesIO(data)); self.assertEqual(book.active.cell(2,2).data_type,'s'); book.close()

    def test_assigned_other_department_faculty_denied(self):
        dept=Department.objects.create(college=self.college,code='OTHER',name='Other'); faculty=self.staff('faculty',dept)
        FacultyCourseAssignment.objects.create(offering=self.offering,faculty=faculty,assigned_by=self.faculty)
        with self.assertRaises(PermissionDenied): course_access(self.offering,faculty,write=True)

    def test_hod_without_department_has_no_access(self):
        hod=self.staff(); hod.department=None; hod.save()
        self.assertEqual(visible_offerings(hod).count(),0)
        with self.assertRaises(PermissionDenied): grades.summary(self.offering,hod)

    def test_wrong_division_and_cross_course_category(self):
        from ..models import ProgramClass
        other_class=ProgramClass.objects.create(college=self.college,program=self.program,name='Second class',sequence=2)
        division=Division.objects.create(college=self.college,program_class=other_class,academic_year=self.year,name='A')
        with self.assertRaises(ValidationError): self.session(division)
        other=CourseOffering.objects.create(college=self.college,code='OTHER',title='Other course',faculty_owner_id=self.faculty.pk,department=self.department,status='published')
        quiz=self.make_quiz(course_offering=other)
        categories=[{'name':'Selected','weight':20,'source':'quiz','assessment_ids':[quiz.pk]},*deepcopy(grades.DEFAULT_CATEGORIES)]
        categories[1]['weight']=30
        with self.assertRaises(ValidationError): grades.configure(self.offering.pk,self.faculty,categories,'Cross-course')

    def test_overlapping_category_assessments_rejected(self):
        rows=[{'name':'First','source':'quiz','assessment_ids':[self.quiz.pk],'weight':25},{'name':'Second','source':'quiz','assessment_ids':[self.quiz.pk],'weight':25},{'name':'Remaining','source':'quiz','assessment_ids':[],'weight':0},{'name':'Tasks','source':'assignment','assessment_ids':[],'weight':50}]
        with self.assertRaises(ValidationError): grades.configure(self.offering.pk,self.faculty,rows,'Duplicate')

    def test_withdrawn_enrollment_historical_correction(self):
        session=self.completed_session('absent'); CourseEnrollment.objects.filter(offering=self.offering).update(is_active=False)
        attendance.mark(session.pk,self.faculty,{self.profile.pk:'present'},'Correct historical record after withdrawal')
        self.assertEqual(session.records.get().status,'present')
        with self.assertRaises(PermissionDenied): attendance.session_access(session,self.student_account)

    def test_later_enrollment_does_not_change_old_roster(self):
        session=self.session(); other=self.student2()
        self.assertEqual(session.records.count(),1)
        with self.assertRaises(ValidationError): attendance.mark(session.pk,self.faculty,{other.pk:'present'},'Not in original class')

    def test_threshold_stale_and_reason_validation(self):
        attendance.configure_threshold(self.offering.pk,self.faculty,80,'Raise threshold',expected_revision=0)
        with self.assertRaises(ValidationError): attendance.configure_threshold(self.offering.pk,self.faculty,70,'Stale',expected_revision=0)
        with self.assertRaises(ValidationError): attendance.configure_threshold(self.offering.pk,self.faculty,70,'')

    def test_live_audit_immutable_and_no_ownership_takeover(self):
        obj=self.live_class(); audit=LiveClassAudit.objects.get()
        with self.assertRaises(ValidationError): audit.save()
        with self.assertRaises(ValidationError): LiveClassAudit.objects.all().update(reason='Changed')
        other=self.staff('faculty'); FacultyCourseAssignment.objects.create(offering=self.offering,faculty=other,assigned_by=self.faculty); obj.owner=other
        with self.assertRaises(PermissionDenied): live.save_live_class(obj,other,'Takeover')

    def test_student_other_division_filter_denied(self):
        division=Division.objects.create(college=self.college,program_class=self.program_class,academic_year=self.year,name='B'); self.student2(division); self.login(self.student_account)
        for name in ('gradebook','attendance','live_classes'):
            self.assertEqual(self.client.get(self.url(name),{'division':division.pk}).status_code,403)

    def test_subject_and_department_attendance_aggregates(self):
        self.completed_session(); self.login(self.faculty)
        response=self.client.get(self.url('attendance'))
        groups=response.context['rollups']; self.assertEqual(len(groups),3)
        self.assertEqual(groups[0]['groups'][0]['percentage'],100)

    def test_legacy_enrollment_still_supported(self):
        CourseEnrollment.objects.filter(offering=self.offering).delete()
        CourseEnrollment.objects.create(offering=self.offering,student_id=self.student_account.pk)
        self.assertEqual(grades.summary(self.offering,self.student_account)['students'],1)
        self.assertEqual(self.session().records.count(),1)
