import io
from datetime import timedelta
from decimal import Decimal

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from openpyxl import Workbook, load_workbook

from colleges.shivaji_polytechnic_college.models import (
    AcademicYear, College, CollegeAccount, CourseEnrollment, CourseOffering,
    Department, Division, FacultyCourseAssignment, Program, ProgramClass,
    Semester, StudentProfile, Subject, Unit,
)
from colleges.shivaji_polytechnic_college.quizzes.models import (
    QuestionBankQuestion, Quiz, QuizAttempt, QuizAuditLog, QuizQuestion, QuizSection,
)
from colleges.shivaji_polytechnic_college.quizzes.services import (
    apply_default_marks, grant_student_extra_time, quiz_roster_status,
    reopen_student_attempt, reset_student_attempt, save_answer,
    start_attempt, submit_attempt,
)


class AdvancedQuizSystemTests(TestCase):
    databases = {'default', 'college_001'}

    def setUp(self):
        self.college, _ = College.objects.using('college_001').get_or_create(
            college_id='001', defaults={'name': 'Quiz Test College'}
        )
        self.dept = Department.objects.using('college_001').create(
            college=self.college, code='CSE', name='Computer Science'
        )
        self.year = AcademicYear.objects.using('college_001').create(
            college=self.college, name='2026-27',
            starts_on='2026-06-01', ends_on='2027-05-31', is_active=True,
        )
        self.program = Program.objects.using('college_001').create(
            college=self.college, department=self.dept, code='BTECH', name='B.Tech CSE'
        )
        self.pclass = ProgramClass.objects.using('college_001').create(
            college=self.college, program=self.program, name='SY', sequence=2
        )
        self.sem = Semester.objects.using('college_001').create(
            college=self.college, program_class=self.pclass, number=3, name='Semester 3', is_open=True
        )
        self.div = Division.objects.using('college_001').create(
            college=self.college, program_class=self.pclass, academic_year=self.year, name='Division A'
        )
        self.subject = Subject.objects.using('college_001').create(
            college=self.college, department=self.dept, program_class=self.pclass,
            semester=self.sem, code='CS301', name='Deep Learning'
        )
        self.faculty = CollegeAccount(
            college=self.college, department=self.dept, role=CollegeAccount.Role.FACULTY,
            full_name='Prof. Rao', employee_id='FAC100',
        )
        self.faculty.set_password('Pass!1234')
        self.faculty.save(using='college_001')

        self.s1_acc = CollegeAccount(
            college=self.college, department=self.dept, role=CollegeAccount.Role.STUDENT,
            full_name='Aarav One', enrollment_number='2026CS001',
        )
        self.s1_acc.set_password('Pass!1234')
        self.s1_acc.save(using='college_001')
        self.s1 = StudentProfile.objects.using('college_001').create(
            account=self.s1_acc, department=self.dept, program_class=self.pclass,
            semester=self.sem, academic_year=self.year, division=self.div,
        )

        self.s2_acc = CollegeAccount(
            college=self.college, department=self.dept, role=CollegeAccount.Role.STUDENT,
            full_name='Priya Two', enrollment_number='2026CS002',
        )
        self.s2_acc.set_password('Pass!1234')
        self.s2_acc.save(using='college_001')
        self.s2 = StudentProfile.objects.using('college_001').create(
            account=self.s2_acc, department=self.dept, program_class=self.pclass,
            semester=self.sem, academic_year=self.year, division=self.div,
        )

        self.offering = CourseOffering.objects.using('college_001').create(
            college=self.college, code='CS301-26', title='Deep Learning',
            faculty_owner_id=self.faculty.id, department=self.dept,
            academic_year=self.year, program_class=self.pclass,
            semester=self.sem, subject=self.subject, status='published',
        )
        FacultyCourseAssignment.objects.using('college_001').create(
            offering=self.offering, faculty=self.faculty, assigned_by=self.faculty,
        )
        CourseEnrollment.objects.using('college_001').create(
            offering=self.offering, student_id=self.s1_acc.id, student_profile=self.s1,
        )
        CourseEnrollment.objects.using('college_001').create(
            offering=self.offering, student_id=self.s2_acc.id, student_profile=self.s2,
        )
        self.unit = Unit.objects.using('college_001').create(
            offering=self.offering, title='Unit 1: CNN', status='published',
        )

    def login_as(self, acc):
        sess = self.client.session
        sess['college_001_account_id'] = acc.id
        sess['college_001_role'] = acc.role
        sess.save()

    def _make_quiz_excel(self):
        wb = Workbook()
        ws = wb.active
        ws.append(['Question', 'Option A', 'Option B', 'Option C', 'Option D', 'Correct Option', 'Marks'])
        ws.append(['Basic unit of CNN?', 'Pooling', 'ReLU', 'Neurons', 'Filters', 'C', ''])
        ws.append(['Primary CNN use?', 'Sorting', 'Image Classification', 'Hashing', 'Routing', 'B', 3])
        ws.append(['Invalid row no correct?', 'A', 'B', 'C', 'D', 'Z', 2])
        buf = io.BytesIO()
        wb.save(buf)
        return SimpleUploadedFile(
            'questions.xlsx', buf.getvalue(),
            content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        )

    def test_course_builder_add_quiz_separate_from_links_and_student_course_renders(self):
        self.login_as(self.faculty)
        fac_dash = self.client.get(reverse('college_001:dashboard'))
        self.assertEqual(fac_dash.status_code, 200)
        self.assertNotContains(fac_dash, 'question-bank')
        self.assertNotContains(fac_dash, 'Quizzes &amp; Exams')
        builder_get = self.client.get(reverse('college_001:course_builder', args=(self.offering.id,)))
        self.assertEqual(builder_get.status_code, 200)
        self.assertContains(builder_get, '+ Add Quiz')
        self.assertContains(builder_get, 'Allow Review Immediately After Submit')
        self.assertContains(builder_get, 'Allow Review After Quiz Closes')
        self.assertContains(builder_get, 'Do Not Allow Review')
        self.assertNotContains(builder_get, 'Shuffle Answer Options')
        self.assertNotContains(builder_get, 'Theory Question Bank')
        self.assertNotContains(builder_get, 'question-bank')

        now = timezone.localtime(timezone.now())
        resp = self.client.post(reverse('college_001:course_builder', args=(self.offering.id,)), {
            'action': 'add_quiz',
            'unit_id': self.unit.id,
            'title': 'Section 1 CNN Quiz',
            'duration_minutes': 20,
            'default_marks': '2',
            'passing_percentage': '40',
            'attempt_limit': '2',
            'review_visibility': 'after_close',
            'shuffle_questions': '1',
            'shuffle_options': '1',
            'questions_per_page': '1',
            'open_date': (now - timedelta(days=1)).strftime('%Y-%m-%d'),
            'open_hour': '9',
            'open_minute': '30',
            'open_ampm': 'AM',
            'close_date': (now + timedelta(days=1)).strftime('%Y-%m-%d'),
            'close_hour': '5',
            'close_minute': '45',
            'close_ampm': 'PM',
        })
        quiz = Quiz.objects.using('college_001').get(title='Section 1 CNN Quiz')
        self.assertRedirects(resp, reverse('college_001:quiz_questions_manage', args=(quiz.id,)))
        self.assertEqual(quiz.unit_id, self.unit.id)
        self.assertEqual(quiz.default_marks, Decimal('2'))
        self.assertEqual(quiz.passing_percentage, Decimal('40'))
        self.assertEqual(quiz.attempt_limit, 2)
        self.assertEqual(quiz.review_visibility, Quiz.Review.AFTER_CLOSE)
        self.assertTrue(quiz.shuffle_questions)
        self.assertFalse(quiz.shuffle_options)
        self.assertEqual(quiz.questions_per_page, 1)
        self.assertEqual(timezone.localtime(quiz.starts_at).hour, 9)
        self.assertEqual(timezone.localtime(quiz.ends_at).hour, 17)

        # Teacher configures quiz form & questions page -> no Archive button, no Student Perspective link
        self.assertNotContains(builder_get, 'View Student Perspective')
        form_get = self.client.get(reverse('college_001:quiz_manage', args=(quiz.id,)))
        self.assertEqual(form_get.status_code, 200)
        self.assertNotContains(form_get, 'Archive quiz')
        self.assertNotContains(form_get, 'Shuffle Answer Options')
        self.assertContains(form_get, 'Allow Review After Quiz Closes')
        self.assertContains(form_get, 'Do Not Allow Review')
        q_get = self.client.get(reverse('college_001:quiz_questions_manage', args=(quiz.id,)))
        self.assertEqual(q_get.status_code, 200)
        self.assertContains(q_get, 'Add Question One by One')
        self.assertContains(q_get, 'Upload Questions via Excel')
        self.assertNotContains(q_get, 'Target Section')

        # Uploading an MCQ question automatically activates/schedules the quiz (no Save & Start Quiz button needed)
        add_resp = self.client.post(reverse('college_001:quiz_questions_manage', args=(quiz.id,)), {
            'action': 'add_single_question',
            'prompt': 'CNN stands for?',
            'option_text': ['Convolutional Neural Network', 'Central Node Network'],
            'correct_option': ['1'],
            'marks': '2',
        }, follow=True)
        self.assertNotContains(add_resp, 'Save &amp; Start Quiz')
        quiz.refresh_from_db(using='college_001')
        self.assertEqual(quiz.status, Quiz.Status.PUBLISHED)

        new_close_date = (now + timedelta(days=2)).strftime('%Y-%m-%d')
        save_settings_resp = self.client.post(reverse('college_001:quiz_manage', args=(quiz.id,)), {
            'action': 'save_quiz',
            'settings_only': '1',
            'review_options_submitted': '1',
            'selection_mode': 'manual',
            'random_question_count': '0',
            'unit': str(quiz.unit_id),
            'topic': str(quiz.topic_id),
            'status': 'published',
            'score_mode': 'highest',
            'navigation': 'free',
            'monitoring': 'normal',
            'show_attempt_history': 'on',
            'course_offering': str(self.offering.id),
            'title': quiz.title,
            'duration_minutes': '25',
            'attempt_limit': '2',
            'default_marks': '2',
            'passing_percentage': '40',
            'questions_per_page': '1',
            'review_visibility': 'after_close',
            'open_date': (now - timedelta(days=1)).strftime('%Y-%m-%d'),
            'open_hour': '9',
            'open_minute': '30',
            'open_ampm': 'AM',
            'close_date': new_close_date,
            'close_hour': '8',
            'close_minute': '20',
            'close_ampm': 'PM',
        })
        self.assertEqual(save_settings_resp.status_code, 302)
        quiz.refresh_from_db(using='college_001')
        self.assertEqual(timezone.localtime(quiz.ends_at).hour, 20)
        self.assertEqual(timezone.localtime(quiz.ends_at).minute, 20)
        self.assertEqual(quiz.manual_questions.count(), 1)
        self.assertEqual(quiz.status, Quiz.Status.PUBLISHED)

        # Faculty previewing student_course must NOT see Attempt ->
        fac_preview = self.client.get(reverse('college_001:student_course', args=(self.offering.id,)))
        self.assertEqual(fac_preview.status_code, 200)
        self.assertNotContains(fac_preview, 'Attempt &rarr;')

        self.login_as(self.s1_acc)
        stu_dash = self.client.get(reverse('college_001:dashboard'))
        self.assertContains(stu_dash, 'Section 1 CNN Quiz')
        stu_hub = self.client.get(reverse('college_001:student_all_quizzes'))
        self.assertContains(stu_hub, 'Section 1 CNN Quiz')
        stu_course = self.client.get(reverse('college_001:student_course', args=(self.offering.id,)))
        self.assertContains(stu_course, 'Section 1 CNN Quiz')
        stu_detail = self.client.get(reverse('college_001:student_quiz_detail', args=(quiz.id,)))
        self.assertContains(stu_detail, 'Passing Marks')

    def test_excel_import_single_upload_default_marks_and_override(self):
        now = timezone.now()
        quiz = Quiz.objects.using('college_001').create(
            college=self.college, course_offering=self.offering, unit=self.unit,
            faculty_owner=self.faculty, title='CNN Evaluation', status=Quiz.Status.DRAFT,
            starts_at=now - timedelta(minutes=5), ends_at=now + timedelta(hours=2),
            duration_minutes=30, default_marks=Decimal('2'),
        )
        sec = QuizSection.objects.using('college_001').create(quiz=quiz, title='Section A', sequence=1)
        self.login_as(self.faculty)

        # Download template
        tpl = self.client.get(reverse('college_001:download_question_import_template'))
        self.assertEqual(tpl.status_code, 200)

        # Bulk Excel import (2 valid, 1 invalid)
        r_imp = self.client.post(reverse('college_001:quiz_questions_manage', args=(quiz.id,)), {
            'action': 'import_excel_questions',
            'section_id': sec.id,
            'question_file': self._make_quiz_excel(),
        })
        self.assertEqual(r_imp.status_code, 302)
        qqs = list(QuizQuestion.objects.using('college_001').filter(quiz=quiz).order_by('sequence'))
        self.assertEqual(len(qqs), 2)
        self.assertEqual(qqs[0].points, Decimal('2'))   # defaulted
        self.assertTrue(qqs[0].uses_default_marks)
        self.assertEqual(qqs[1].points, Decimal('3'))   # custom from excel
        self.assertFalse(qqs[1].uses_default_marks)

        # Update quiz default marks to 5 -> qqs[0] becomes 5, qqs[1] stays 3
        apply_default_marks(quiz, Decimal('5'))
        qqs[0].refresh_from_db(using='college_001')
        qqs[1].refresh_from_db(using='college_001')
        self.assertEqual(qqs[0].points, Decimal('5'))
        self.assertEqual(qqs[1].points, Decimal('3'))

        # Add single descriptive question inline
        r_single = self.client.post(reverse('college_001:quiz_questions_manage', args=(quiz.id,)), {
            'action': 'add_single_question',
            'section_id': sec.id,
            'question_type': 'descriptive',
            'marks': '4',
            'prompt': 'Explain backpropagation in CNN.',
        })
        self.assertEqual(r_single.status_code, 302)
        self.assertEqual(QuizQuestion.objects.using('college_001').filter(quiz=quiz).count(), 3)

    def test_clear_response_flag_summary_attempted_unattempted_export_and_review_gating(self):
        now = timezone.now()
        quiz = Quiz.objects.using('college_001').create(
            college=self.college, course_offering=self.offering, unit=self.unit,
            faculty_owner=self.faculty, title='Resilient Exam', status=Quiz.Status.PUBLISHED,
            starts_at=now - timedelta(minutes=5), ends_at=now + timedelta(hours=2),
            duration_minutes=15, default_marks=Decimal('2'),
            negative_marking_enabled=True, review_visibility=Quiz.Review.HIDDEN,
        )
        self.login_as(self.faculty)
        self.client.post(reverse('college_001:quiz_questions_manage', args=(quiz.id,)), {
            'action': 'add_single_question',
            'question_type': 'single',
            'marks': '2',
            'prompt': 'Pick option B',
            'option_text': ['Wrong A', 'Right B', 'Wrong C', 'Wrong D'],
            'correct_option': ['2'],
            'explanation': 'B is right.',
        })
        qq = QuizQuestion.objects.using('college_001').get(quiz=quiz)
        qq.negative_marks = Decimal('0.5')
        qq.save(using='college_001', update_fields=['negative_marks'])

        # Verify Teacher Question Preview matches Moodle review card + Edit Question + Delete Question + Option Letters
        teacher_q_page = self.client.get(reverse('college_001:quiz_questions_manage', args=(quiz.id,)))
        self.assertContains(teacher_q_page, 'The correct answer is:')
        self.assertContains(teacher_q_page, 'Right B')
        self.assertContains(teacher_q_page, '>a.<')
        self.assertContains(teacher_q_page, '>b.<')
        self.assertContains(teacher_q_page, 'Edit Question')
        self.assertContains(teacher_q_page, 'Delete Question')
        self.assertContains(teacher_q_page, 'Quiz navigation')
        self.assertNotContains(teacher_q_page, 'update_correct_option')

        # Verify teacher edits question options/answer/marks through Edit Question button action and restores
        self.client.post(reverse('college_001:quiz_questions_manage', args=(quiz.id,)), {
            'action': 'edit_question',
            'quiz_question_id': qq.id,
            'prompt': 'Pick option C updated',
            'option_text': ['Wrong A', 'Wrong B', 'Right C', 'Wrong D'],
            'correct_option': ['3'],
            'marks': '3',
        })
        qq.refresh_from_db(using='college_001')
        qq.question.refresh_from_db(using='college_001')
        self.assertEqual(qq.question.prompt, 'Pick option C updated')
        self.assertEqual(qq.points, Decimal('3'))
        self.assertTrue(qq.question.options.get(sequence=3).is_correct)
        self.client.post(reverse('college_001:quiz_questions_manage', args=(quiz.id,)), {
            'action': 'edit_question',
            'quiz_question_id': qq.id,
            'prompt': 'Pick option B',
            'option_text': ['Wrong A', 'Right B', 'Wrong C', 'Wrong D'],
            'correct_option': ['2'],
            'marks': '2',
        })

        # Student 1 starts, answers, clears, flags, answers, views summary, submits
        att = start_attempt(quiz.id, self.s1, self.college)
        # Verify late-start effective deadline calculation
        late_quiz = Quiz.objects.using('college_001').create(
            college=self.college, course_offering=self.offering, unit=self.unit,
            faculty_owner=self.faculty, title='Closing Soon', status=Quiz.Status.PUBLISHED,
            starts_at=now - timedelta(hours=1), ends_at=now + timedelta(minutes=5),
            duration_minutes=30,
        )
        QuizQuestion.objects.using('college_001').create(
            quiz=late_quiz, question=qq.question, sequence=1, points=2,
        )
        late_att = start_attempt(late_quiz.id, self.s1, self.college, now=now)
        self.assertEqual(late_att.expires_at, late_quiz.ends_at)

        self.login_as(self.s1_acc)
        save_resp = self.client.post(reverse('college_001:quiz_save_answer', args=(att.id,)), {
            'sequence': '1', 'answer': ['1'],
        })
        self.assertEqual(save_resp.status_code, 200)
        self.assertTrue(save_resp.json()['is_answered'])

        # Clear response + Flag
        clear_resp = self.client.post(reverse('college_001:quiz_save_answer', args=(att.id,)), {
            'sequence': '1', 'clear_response': '1', 'is_flagged': '1',
        })
        self.assertEqual(clear_resp.status_code, 200)
        self.assertFalse(clear_resp.json()['is_answered'])
        self.assertTrue(clear_resp.json()['is_flagged'])

        # Re-answer wrong option -> negative marks (-0.5)
        save_answer(att.id, self.s1, 1, ['0'])
        summary = self.client.get(reverse('college_001:student_attempt_summary', args=(att.id,)))
        self.assertEqual(summary.status_code, 200)
        submit_attempt(att.id, self.s1)
        att.refresh_from_db(using='college_001')
        self.assertEqual(att.earned_points, Decimal('-0.50'))

        # Review HIDDEN -> must say "Review not permitted." and hide correct option/explanation
        rev_hidden = self.client.get(reverse('college_001:student_quiz_results', args=(quiz.id,)))
        self.assertContains(rev_hidden, 'Review not permitted')
        self.assertNotContains(rev_hidden, 'B is right.')

        # Enable IMMEDIATE review -> reveals Moodle feedback
        quiz.review_visibility = Quiz.Review.IMMEDIATE
        quiz.save(using='college_001', update_fields=['review_visibility'])
        rev_open = self.client.get(reverse('college_001:student_quiz_results', args=(quiz.id,)))
        self.assertContains(rev_open, 'The correct answer is:')
        self.assertContains(rev_open, 'Right B')
        self.assertContains(rev_open, 'B is right.')

        # Teacher roster: Student 1 attempted, Student 2 unattempted
        roster = quiz_roster_status(quiz)
        self.assertEqual(roster['counts']['attempted'], 1)
        self.assertEqual(roster['counts']['unattempted'], 1)
        self.assertEqual(roster['attempted_rows'][0]['roll_number'], '2026CS001')
        self.assertEqual(roster['unattempted_rows'][0]['roll_number'], '2026CS002')

        self.login_as(self.faculty)
        analytics_get = self.client.get(reverse('college_001:quiz_analytics', args=(quiz.id,)))
        self.assertEqual(analytics_get.status_code, 200)
        self.assertContains(analytics_get, '2026CS001')
        self.assertContains(analytics_get, '2026CS002')
        self.assertNotContains(analytics_get, 'Question-wise Analysis')

        # Even after student attempts exist, teacher can still open Settings & increase timing (no lock / no manual grading)
        settings_after_att = self.client.get(reverse('college_001:quiz_manage', args=(quiz.id,)))
        self.assertEqual(settings_after_att.status_code, 200)
        self.assertNotContains(settings_after_att, 'Manual grading')
        self.assertNotContains(settings_after_att, 'Archive quiz')
        self.assertContains(settings_after_att, 'Allow Review Immediately After Submit')
        ext_day = (timezone.localtime(quiz.ends_at) + timedelta(days=1)).strftime('%Y-%m-%d')
        old_end = quiz.ends_at
        ext_resp = self.client.post(reverse('college_001:quiz_manage', args=(quiz.id,)), {
            'action': 'save_quiz',
            'settings_only': '1',
            'review_options_submitted': '1',
            'selection_mode': 'manual',
            'random_question_count': '0',
            'status': 'published',
            'score_mode': 'highest',
            'navigation': 'free',
            'monitoring': 'normal',
            'show_attempt_history': 'on',
            'course_offering': str(self.offering.id),
            'title': quiz.title,
            'duration_minutes': '30',
            'attempt_limit': '1',
            'default_marks': '2',
            'passing_percentage': '40',
            'questions_per_page': '1',
            'review_visibility': 'immediate',
            'open_date': timezone.localtime(quiz.starts_at).strftime('%Y-%m-%d'),
            'open_hour': '9',
            'open_minute': '00',
            'open_ampm': 'AM',
            'close_date': ext_day,
            'close_hour': '9',
            'close_minute': '30',
            'close_ampm': 'PM',
        })
        self.assertEqual(ext_resp.status_code, 302)
        quiz.refresh_from_db(using='college_001')
        self.assertGreater(quiz.ends_at, old_end)
        self.assertEqual(quiz.manual_questions.count(), 1)
        dl = self.client.get(reverse('college_001:quiz_analytics', args=(quiz.id,)) + '?format=attempted_xlsx')
        self.assertEqual(dl.status_code, 200)
        wb = load_workbook(io.BytesIO(dl.content))
        rows = list(wb.active.iter_rows(values_only=True))
        self.assertIn('Result', rows[0])
        self.assertEqual(rows[1][0], '2026CS001')
        self.assertEqual(rows[1][1], 'Aarav One')
        self.assertEqual(rows[1][rows[0].index('Result')], 'Fail')

        # Audited reopen + reset
        reopened = reopen_student_attempt(att.id, self.faculty, self.college, 10, 'Network cut')
        self.assertEqual(reopened.state, QuizAttempt.State.IN_PROGRESS)
        grant_student_extra_time(att.id, self.faculty, self.college, 5, 'Extra time')
        reset_student_attempt(att.id, self.faculty, self.college, 'Clean reset')
        self.assertEqual(QuizAuditLog.objects.using('college_001').filter(quiz=quiz).count(), 3)
