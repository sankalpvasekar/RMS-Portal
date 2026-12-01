from datetime import timedelta
from decimal import Decimal

from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from django.core.management import call_command

from colleges.shivaji_polytechnic_college.models import (
    AcademicYear, College, CollegeAccount, CourseEnrollment, CourseOffering,
    Department, Division, FacultyCourseAssignment, Program, ProgramClass,
    Semester, StudentProfile, Subject, Topic, Unit,
)
from colleges.shivaji_polytechnic_college.quizzes.models import (
    AttemptAnswer, AttemptQuestion, QuestionBankQuestion, QuestionOption,
    Quiz, QuizAttempt, QuizPublicationEvent, QuizQuestion, QuizResult,
)
from colleges.shivaji_polytechnic_college.quizzes.forms import QuestionBankForm, QuizForm
from colleges.shivaji_polytechnic_college.quizzes.services import (
    _grade_objective, extend_quiz, faculty_quiz, grade_short_answer,
    grant_retake, publish_results, record_tab_switch, save_answer,
    save_quiz_form, start_attempt, student_quiz, submit_attempt,
)


class QuizSystemTests(TestCase):
    databases = {'default', 'college_001'}

    def setUp(self):
        self.college, _ = College.objects.using('college_001').get_or_create(
            college_id='001', defaults={'name': 'Quiz College'}
        )
        self.department = Department.objects.using('college_001').create(
            college=self.college, code='CSE', name='Computer Science'
        )
        self.year = AcademicYear.objects.using('college_001').create(
            college=self.college, name='2026-27',
            starts_on='2026-06-01', ends_on='2027-05-31',
        )
        self.program = Program.objects.using('college_001').create(
            college=self.college, department=self.department,
            code='DCS', name='Diploma in Computer Science',
        )
        self.program_class = ProgramClass.objects.using('college_001').create(
            college=self.college, program=self.program, name='FY', sequence=1,
        )
        self.semester = Semester.objects.using('college_001').create(
            college=self.college, program_class=self.program_class,
            number=1, name='Semester 1',
        )
        self.division = Division.objects.using('college_001').create(
            college=self.college, program_class=self.program_class,
            academic_year=self.year, name='A',
        )
        self.subject = Subject.objects.using('college_001').create(
            college=self.college, department=self.department,
            program_class=self.program_class, semester=self.semester,
            code='CS101', name='Programming',
        )
        self.faculty = self.make_account(CollegeAccount.Role.FACULTY, 'EMP-F', 'Faculty')
        self.student_account = self.make_account(
            CollegeAccount.Role.STUDENT, 'ENR-1', 'Student'
        )
        self.profile = StudentProfile.objects.using('college_001').create(
            account=self.student_account, department=self.department,
            program_class=self.program_class, academic_year=self.year,
            division=self.division,
        )
        self.offering = CourseOffering.objects.using('college_001').create(
            college=self.college, code='CS101-26', title='Programming I',
            faculty_owner_id=self.faculty.id, department=self.department,
            academic_year=self.year, program_class=self.program_class,
            semester=self.semester, subject=self.subject, status='published',
        )
        FacultyCourseAssignment.objects.using('college_001').create(
            offering=self.offering, faculty=self.faculty, assigned_by=self.faculty,
        )
        CourseEnrollment.objects.using('college_001').create(
            offering=self.offering, student_id=self.student_account.id,
            student_profile=self.profile,
        )
        self.unit = Unit.objects.using('college_001').create(
            offering=self.offering, title='Unit 1', status='published',
        )
        self.topic = Topic.objects.using('college_001').create(
            unit=self.unit, title='Topic 1', status='published',
        )
        self.question = self.make_question()
        self.quiz = self.make_quiz()
        QuizQuestion.objects.using('college_001').create(
            quiz=self.quiz, question=self.question, sequence=1, points=1,
        )

    def make_account(self, role, identifier, name):
        account = CollegeAccount(
            college=self.college, department=self.department,
            role=role, full_name=name,
            employee_id=identifier if role == CollegeAccount.Role.FACULTY else '',
            enrollment_number=identifier if role == CollegeAccount.Role.STUDENT else '',
        )
        account.set_password('StrongPass!2026')
        account.save(using='college_001')
        return account

    def make_question(self, kind=QuestionBankQuestion.Type.SINGLE, *, correct=(0,)):
        question = QuestionBankQuestion.objects.using('college_001').create(
            college=self.college, owner=self.faculty, subject=self.subject,
            unit=self.unit, topic=self.topic, question_type=kind,
            prompt=f'Question {kind}',
            accepted_answers=['42'] if kind == QuestionBankQuestion.Type.FILL_BLANK else [],
        )
        if kind in (
            QuestionBankQuestion.Type.SINGLE,
            QuestionBankQuestion.Type.MULTIPLE,
            QuestionBankQuestion.Type.TRUE_FALSE,
        ):
            options = ['True', 'False'] if kind == QuestionBankQuestion.Type.TRUE_FALSE else [
                'Option A', 'Option B', 'Option C',
            ]
            for index, text in enumerate(options):
                QuestionOption.objects.using('college_001').create(
                    question=question, sequence=index + 1,
                    text=text, is_correct=index in correct,
                )
        return question

    def make_quiz(self, **overrides):
        now = timezone.now()
        values = {
            'college': self.college,
            'course_offering': self.offering,
            'faculty_owner': self.faculty,
            'title': 'Unit assessment',
            'status': Quiz.Status.PUBLISHED,
            'starts_at': now - timedelta(minutes=5),
            'ends_at': now + timedelta(hours=2),
            'duration_minutes': 30,
            'attempt_limit': 1,
            'selection_mode': Quiz.Selection.MANUAL,
        }
        values.update(overrides)
        return Quiz.objects.using('college_001').create(**values)

    def use_account(self, account):
        session = self.client.session
        session['college_001_account_id'] = account.id
        session['college_001_role'] = account.role
        session.save()

    def test_objective_question_types_and_exact_multiple_match(self):
        single = self.question.question_type
        self.assertTrue(_grade_objective(self.attempt_question_for(self.question), 0))
        multi = self.make_question(QuestionBankQuestion.Type.MULTIPLE, correct=(0, 2))
        self.assertTrue(_grade_objective(self.attempt_question_for(multi), [0, 2]))
        self.assertFalse(_grade_objective(self.attempt_question_for(multi), [0]))
        true_false = self.make_question(QuestionBankQuestion.Type.TRUE_FALSE, correct=(1,))
        self.assertTrue(_grade_objective(self.attempt_question_for(true_false), 1))
        fill = self.make_question(QuestionBankQuestion.Type.FILL_BLANK)
        self.assertTrue(_grade_objective(self.attempt_question_for(fill), ' 42 '))
        short = self.make_question(QuestionBankQuestion.Type.SHORT)
        self.assertIsNone(_grade_objective(self.attempt_question_for(short), 'written response'))
        self.assertEqual(single, QuestionBankQuestion.Type.SINGLE)

    def attempt_question_for(self, question):
        return AttemptQuestion(
            question_snapshot={
                'type': question.question_type,
                'accepted_answers': question.accepted_answers,
                'case_sensitive': question.case_sensitive,
                'options': [
                    {'text': option.text, 'is_correct': option.is_correct}
                    for option in question.options.order_by('sequence')
                ],
            }
        )

    def test_manual_question_attempt_is_stable_across_refresh(self):
        first = start_attempt(self.quiz.id, self.profile, self.college)
        refreshed = start_attempt(self.quiz.id, self.profile, self.college)
        self.assertEqual(first.id, refreshed.id)
        initial = list(first.questions.values_list('bank_question_id', 'option_order'))
        after = list(refreshed.questions.values_list('bank_question_id', 'option_order'))
        self.assertEqual(initial, after)
        self.assertEqual(len(initial), 1)

    def test_random_selection_has_no_duplicates_and_stable_order(self):
        for _ in range(1, 5):
            self.make_question()
        quiz = self.make_quiz(
            selection_mode=Quiz.Selection.RANDOM,
            random_question_count=4, shuffle_questions=True, shuffle_options=True,
        )
        first = start_attempt(quiz.id, self.profile, self.college)
        order = list(first.questions.values_list('bank_question_id', 'option_order'))
        self.assertEqual(len(order), len(set(item[0] for item in order)))
        self.assertEqual(order, list(first.questions.values_list('bank_question_id', 'option_order')))
        self.assertEqual(first.id, start_attempt(quiz.id, self.profile, self.college).id)

    def test_overlapping_random_distributions_cannot_duplicate_questions(self):
        quiz = self.make_quiz(
            selection_mode=Quiz.Selection.RANDOM,
            random_question_count=2,
            question_distribution=[
                {'unit_id': self.unit.id, 'topic_id': None, 'count': 1},
                {'unit_id': self.unit.id, 'topic_id': self.topic.id, 'count': 1},
            ],
        )
        with self.assertRaises(ValidationError):
            start_attempt(quiz.id, self.profile, self.college)
        self.assertFalse(QuizAttempt.objects.using('college_001').filter(quiz=quiz).exists())

    def test_answer_autosave_and_expiry_are_server_authoritative(self):
        attempt = start_attempt(self.quiz.id, self.profile, self.college)
        saved = save_answer(attempt.id, self.profile, 1, ['0'])
        self.assertEqual(saved.answer, 0)
        attempt.refresh_from_db(using='college_001')
        expired_at = attempt.expires_at + timedelta(seconds=1)
        self.assertIsNone(save_answer(
            attempt.id, self.profile, 1, ['1'], now=expired_at
        ))
        attempt.refresh_from_db(using='college_001')
        self.assertEqual(attempt.state, QuizAttempt.State.EXPIRED)
        self.assertTrue(attempt.auto_submitted)
        self.assertEqual(attempt.earned_points, Decimal('1'))

    def test_duplicate_submission_is_idempotent_and_wrong_key_denied(self):
        attempt = start_attempt(self.quiz.id, self.profile, self.college)
        with self.assertRaises(PermissionDenied):
            submit_attempt(attempt.id, self.profile, submission_key='wrong')
        first = submit_attempt(attempt.id, self.profile)
        second = submit_attempt(attempt.id, self.profile)
        self.assertEqual(first.submitted_at, second.submitted_at)
        self.assertEqual(QuizAttempt.objects.using('college_001').filter(
            quiz=self.quiz, student=self.profile
        ).count(), 1)

    def test_attempt_limit_and_audited_special_retake(self):
        first = start_attempt(self.quiz.id, self.profile, self.college)
        submit_attempt(first.id, self.profile)
        grant = grant_retake(
            self.quiz.id, self.faculty, self.college, self.profile,
            'Approved after a connectivity issue.',
        )
        second = start_attempt(self.quiz.id, self.profile, self.college)
        grant.refresh_from_db(using='college_001')
        self.assertEqual(second.attempt_number, 2)
        self.assertEqual(second.retake_grant_id, grant.id)
        self.assertIsNotNone(grant.consumed_at)
        submit_attempt(second.id, self.profile)
        with self.assertRaises(ValidationError):
            start_attempt(self.quiz.id, self.profile, self.college)

    def test_unenrolled_student_and_other_college_are_denied(self):
        outsider = self.make_account(
            CollegeAccount.Role.STUDENT, 'ENR-OUT', 'Outsider'
        )
        outsider_profile = StudentProfile.objects.using('college_001').create(
            account=outsider, department=self.department,
            program_class=self.program_class, academic_year=self.year,
            division=self.division,
        )
        with self.assertRaises(PermissionDenied):
            student_quiz(self.quiz.id, outsider_profile, self.college)
        other_college = College.objects.using('college_001').create(
            college_id='002', name='Other College'
        )
        with self.assertRaises(PermissionDenied):
            student_quiz(self.quiz.id, self.profile, other_college)

    def test_faculty_private_question_bank_and_quiz_owner(self):
        other_faculty = self.make_account(
            CollegeAccount.Role.FACULTY, 'EMP-OTHER', 'Other Faculty'
        )
        with self.assertRaises(PermissionDenied):
            faculty_quiz(self.quiz.id, other_faculty, self.college)
        self.use_account(other_faculty)
        response = self.client.get(reverse(
            'college_001:question_edit', args=(self.question.id,)
        ))
        self.assertEqual(response.status_code, 404)

    def test_result_publication_requires_evaluation_and_locks_marks(self):
        attempt = start_attempt(self.quiz.id, self.profile, self.college)
        save_answer(attempt.id, self.profile, 1, ['0'])
        submit_attempt(attempt.id, self.profile)
        with self.assertRaises(ValidationError):
            publish_results(
                self.quiz.id, self.faculty, self.college, confirmation='wrong'
            )
        results = publish_results(
            self.quiz.id, self.faculty, self.college, confirmation='PUBLISH'
        )
        self.assertEqual(len(results), 1)
        self.assertEqual(QuizResult.objects.using('college_001').get().earned_points, Decimal('1'))
        with self.assertRaises(ValidationError):
            QuizResult.objects.filter(pk=results[0].pk).update(earned_points=0)
        with self.assertRaises(ValidationError):
            results[0].delete()
        event = QuizPublicationEvent.objects.using('college_001').get()
        with self.assertRaises(ValidationError):
            event.delete()

    def test_short_answer_requires_manual_grading_before_publication(self):
        question = self.make_question(QuestionBankQuestion.Type.SHORT)
        quiz = self.make_quiz(title='Written assessment')
        QuizQuestion.objects.using('college_001').create(
            quiz=quiz, question=question, sequence=1, points=2,
        )
        attempt = start_attempt(quiz.id, self.profile, self.college)
        save_answer(attempt.id, self.profile, 1, ['explain the concept'])
        submit_attempt(attempt.id, self.profile)
        attempt.refresh_from_db(using='college_001')
        self.assertFalse(attempt.evaluation_complete)
        answer = AttemptAnswer.objects.using('college_001').get(
            attempt_question__attempt=attempt
        )
        with self.assertRaises(ValidationError):
            publish_results(
                quiz.id, self.faculty, self.college, confirmation='PUBLISH'
            )
        grade_short_answer(
            answer.id, self.faculty, self.college, Decimal('1.5'), 'Good explanation.'
        )
        result = publish_results(
            quiz.id, self.faculty, self.college, confirmation='PUBLISH'
        )
        self.assertEqual(result[0].earned_points, Decimal('1.5'))

    def test_latest_and_highest_final_scores(self):
        first = start_attempt(self.quiz.id, self.profile, self.college)
        save_answer(first.id, self.profile, 1, ['1'])
        submit_attempt(first.id, self.profile)
        grant_retake(self.quiz.id, self.faculty, self.college, self.profile, 'Second attempt.')
        second = start_attempt(self.quiz.id, self.profile, self.college)
        save_answer(second.id, self.profile, 1, ['0'])
        submit_attempt(second.id, self.profile)
        self.quiz.score_mode = Quiz.ScoreMode.LATEST
        self.quiz.save(using='college_001', update_fields=['score_mode'])
        latest = publish_results(
            self.quiz.id, self.faculty, self.college, confirmation='PUBLISH'
        )[0]
        self.assertEqual(latest.attempt_id, second.id)

    def test_highest_final_score_uses_best_fully_evaluated_attempt(self):
        first = start_attempt(self.quiz.id, self.profile, self.college)
        save_answer(first.id, self.profile, 1, ['0'])
        submit_attempt(first.id, self.profile)
        grant_retake(self.quiz.id, self.faculty, self.college, self.profile, 'Second attempt.')
        second = start_attempt(self.quiz.id, self.profile, self.college)
        save_answer(second.id, self.profile, 1, ['1'])
        submit_attempt(second.id, self.profile)
        self.quiz.score_mode = Quiz.ScoreMode.HIGHEST
        self.quiz.save(using='college_001', update_fields=['score_mode'])
        result = publish_results(
            self.quiz.id, self.faculty, self.college, confirmation='PUBLISH'
        )[0]
        self.assertEqual(result.attempt_id, first.id)

    def test_division_extension_is_audited_and_does_not_reopen_submitted_attempt(self):
        self.quiz.duration_minutes = 240
        self.quiz.save(using='college_001', update_fields=['duration_minutes'])
        active = start_attempt(self.quiz.id, self.profile, self.college)
        new_end = self.quiz.ends_at + timedelta(hours=3)
        extension = extend_quiz(
            self.quiz.id, self.faculty, self.college,
            new_end, 'Campus network outage.', self.division,
        )
        self.assertEqual(extension.division_id, self.division.id)
        active.refresh_from_db(using='college_001')
        self.assertEqual(active.expires_at, min(
            active.started_at + timedelta(minutes=self.quiz.duration_minutes), new_end
        ))
        submitted = submit_attempt(active.id, self.profile)
        self.assertEqual(submitted.state, QuizAttempt.State.SUBMITTED)
        extend_quiz(
            self.quiz.id, self.faculty, self.college,
            new_end + timedelta(hours=1), 'Additional time for the division.',
            self.division,
        )
        submitted.refresh_from_db(using='college_001')
        self.assertEqual(submitted.state, QuizAttempt.State.SUBMITTED)

    def test_quiz_management_requires_faculty_role(self):
        self.use_account(self.student_account)
        response = self.client.get(reverse('college_001:faculty_quizzes'))
        self.assertEqual(response.status_code, 403)

    def test_student_instructions_and_attempt_pages_render(self):
        self.use_account(self.student_account)
        detail = self.client.get(reverse(
            'college_001:student_quiz_detail', args=(self.quiz.id,)
        ))
        self.assertEqual(detail.status_code, 200)
        start = self.client.post(reverse(
            'college_001:student_quiz_detail', args=(self.quiz.id,)
        ))
        attempt = QuizAttempt.objects.using('college_001').get(quiz=self.quiz)
        self.assertEqual(start.status_code, 302)
        response = self.client.get(reverse(
            'college_001:quiz_attempt', args=(attempt.id,)
        ))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Question single')

    def test_faculty_management_and_analytics_pages_render_and_export(self):
        self.use_account(self.faculty)
        pages = (
            ('college_001:quiz_grading', self.quiz.id),
            ('college_001:quiz_publish', self.quiz.id),
            ('college_001:quiz_retake', self.quiz.id),
            ('college_001:quiz_extension', self.quiz.id),
            ('college_001:quiz_analytics', self.quiz.id),
        )
        for name, object_id in pages:
            response = self.client.get(reverse(name, args=(object_id,)))
            self.assertEqual(response.status_code, 200, name)
        excel = self.client.get(
            reverse('college_001:quiz_analytics', args=(self.quiz.id,)) + '?format=xlsx'
        )
        self.assertEqual(
            excel['Content-Type'],
            'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        )
        pdf = self.client.get(
            reverse('college_001:quiz_analytics', args=(self.quiz.id,)) + '?format=pdf'
        )
        self.assertEqual(pdf['Content-Type'], 'application/pdf')

    def test_faculty_quiz_and_question_bank_forms_render_and_save_versions(self):
        self.use_account(self.faculty)
        form_response = self.client.get(reverse(
            'college_001:quiz_manage', args=(self.quiz.id,)
        ))
        self.assertEqual(form_response.status_code, 200)
        self.assertContains(form_response, 'Save quiz')
        bank_response = self.client.get(reverse('college_001:question_bank'))
        self.assertEqual(bank_response.status_code, 200)
        form = QuestionBankForm({
            'subject': self.subject.id,
            'unit': self.unit.id,
            'topic': self.topic.id,
            'question_type': QuestionBankQuestion.Type.SINGLE,
            'prompt': 'Updated prompt',
            'explanation': 'Explanation',
            'case_sensitive': False,
            'options_text': 'First\nSecond',
            'correct_option_numbers': '2',
            'accepted_answers_text': '',
        }, instance=self.question, faculty=self.faculty, college=self.college)
        self.assertTrue(form.is_valid(), form.errors)
        from colleges.shivaji_polytechnic_college.quizzes.services import save_bank_question
        updated = save_bank_question(form, self.faculty, self.college)
        self.assertEqual(updated.version, 2)
        self.assertEqual(updated.versions.count(), 2)

    def test_faculty_can_schedule_a_database_backed_quiz(self):
        now = timezone.localtime(timezone.now())
        form = QuizForm({
            'course_offering': self.offering.id,
            'unit': '',
            'topic': '',
            'title': 'Scheduled assessment',
            'instructions': 'Read carefully.',
            'status': Quiz.Status.SCHEDULED,
            'starts_at': (now + timedelta(days=1)).strftime('%Y-%m-%dT%H:%M'),
            'ends_at': (now + timedelta(days=2)).strftime('%Y-%m-%dT%H:%M'),
            'duration_minutes': 45,
            'attempt_limit': 2,
            'score_mode': Quiz.ScoreMode.HIGHEST,
            'navigation': Quiz.Navigation.FREE,
            'review_visibility': Quiz.Review.AFTER_PUBLICATION,
            'show_attempt_history': 'on',
            'monitoring': Quiz.Monitoring.NORMAL,
            'selection_mode': Quiz.Selection.MANUAL,
            'random_question_count': 0,
            'manual_questions': [self.question.id],
        }, faculty=self.faculty, college=self.college)
        self.assertTrue(form.is_valid(), form.errors)
        quiz = save_quiz_form(form, self.faculty, self.college)
        self.assertEqual(quiz.status, Quiz.Status.SCHEDULED)
        self.assertEqual(quiz.manual_questions.count(), 1)
        self.assertTrue(self.profile.quiznotification_set.filter(
            quiz=quiz, notification_type='new_quiz'
        ).exists())

    def test_upcoming_quiz_reminders_are_idempotent(self):
        self.quiz.starts_at = timezone.now() + timedelta(minutes=30)
        self.quiz.save(using='college_001', update_fields=['starts_at'])
        call_command('send_upcoming_quiz_reminders', within_minutes=60, verbosity=0)
        first_count = self.profile.quiznotification_set.count()
        call_command('send_upcoming_quiz_reminders', within_minutes=60, verbosity=0)
        self.assertEqual(first_count, 1)
        self.assertEqual(self.profile.quiznotification_set.count(), first_count)

    def test_tab_switch_monitoring_records_events_without_auto_accusations(self):
        quiz = self.make_quiz(monitoring=Quiz.Monitoring.TAB_SWITCH)
        QuizQuestion.objects.using('college_001').create(
            quiz=quiz, question=self.question, sequence=1, points=1,
        )
        attempt = start_attempt(quiz.id, self.profile, self.college)
        record_tab_switch(attempt, self.profile)
        record_tab_switch(attempt, self.profile)
        self.assertEqual(attempt.monitoring_events.count(), 2)

    def test_archived_quiz_preserves_attempt_history_but_blocks_new_attempts(self):
        attempt = start_attempt(self.quiz.id, self.profile, self.college)
        submit_attempt(attempt.id, self.profile)
        self.quiz.status = Quiz.Status.ARCHIVED
        self.quiz.save(using='college_001', update_fields=['status'])
        self.assertEqual(student_quiz(self.quiz.id, self.profile, self.college).id, self.quiz.id)
        with self.assertRaises(ValidationError):
            start_attempt(self.quiz.id, self.profile, self.college)

    def test_learning_material_uploads_are_not_quiz_resources(self):
        from colleges.shivaji_polytechnic_college.models import LearningResource

        self.assertFalse(any(
            hasattr(field, 'upload_to') and field.upload_to
            for field in LearningResource._meta.fields
        ))
