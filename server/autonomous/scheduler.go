package autonomous

import (
	"context"
	"math/rand/v2"
	"strings"
	"time"

	"github.com/robfig/cron/v3"
	"go.uber.org/zap"
	"gorm.io/gorm"

	"github.com/crestalnetwork/intentkit/server/engine"
	"github.com/crestalnetwork/intentkit/server/models"
	"github.com/crestalnetwork/intentkit/server/tool"
)

// Scheduler timing.
const (
	// misfireGrace is how late a run may still start: a slot missed by a
	// stall, a restart or saturated instances runs if it is at most this
	// old. Missed slots coalesce into the latest one.
	misfireGrace = 5 * time.Minute
	// parkFor delays the next look at a task whose stored cron cannot run.
	parkFor = 24 * time.Hour
	// tickJitter spreads the instances' wakeups a little.
	tickJitter = 2 * time.Second

	xianPendingChannel = "intentkit:xian_event:pending"

	heartbeatKey = "intentkit:heartbeat:autonomous"
	heartbeatTTL = 16 * time.Minute
)

// Scheduler claims due work on startup and once a minute. Xian events also
// wake it as soon as the listener commits a pending prompt. Only the database
// decides which instance claims each run, even after missed or repeated wakes.
type Scheduler struct {
	// Runner executes the claimed runs (set Runner.Lead for lead tasks).
	Runner *Runner
	// MaxParallel bounds the scheduled runs this instance executes at
	// once. Zero means a quarter of MAX_CONCURRENT_RUNS (at least 1).
	MaxParallel int

	env *tool.Env
	log *zap.Logger
	sem chan struct{}
}

// NewScheduler returns a scheduler with its own runner.
func NewScheduler(env *tool.Env, eng *engine.Engine) *Scheduler {
	runner := NewRunner(env, eng)
	runner.slotFreed = make(chan struct{}, 1)
	return &Scheduler{Runner: runner, env: env, log: env.Log.Named("autonomous")}
}

// Run schedules until ctx ends. Started runs continue; Runner.Wait waits
// for them.
func (s *Scheduler) Run(ctx context.Context) error {
	s.init()
	var events <-chan any
	if s.env.Redis != nil {
		sub := s.env.Redis.Subscribe(ctx, xianPendingChannel)
		defer func() { _ = sub.Close() }()
		// A (re)subscription also wakes us to recover missed publications.
		events = sub.ChannelWithSubscriptions()
	}
	timer := time.NewTimer(0)
	defer timer.Stop()
	for {
		select {
		case <-ctx.Done():
			return nil
		case <-timer.C:
			s.heartbeat(ctx)
			s.tick(ctx, time.Now(), true)
			now := time.Now()
			timer.Reset(now.Truncate(time.Minute).Add(time.Minute).Sub(now) + rand.N(tickJitter))
			continue
		case _, ok := <-events:
			if !ok {
				events = nil
			}
		case <-s.Runner.slotFreed:
		}
		s.tick(ctx, time.Now(), false)
	}
}

func (s *Scheduler) init() {
	n := s.MaxParallel
	if n <= 0 {
		n = max(1, s.env.Config.MaxConcurrentRuns/4)
	}
	s.sem = make(chan struct{}, n)
}

// tick claims and starts the runs due at now, up to the free run slots.
// Only tick acquires slots, so the free count cannot shrink meanwhile.
func (s *Scheduler) tick(ctx context.Context, now time.Time, includeCron bool) {
	free := cap(s.sem) - len(s.sem)
	if free == 0 {
		return
	}
	runs, err := s.claimDue(ctx, now, free, includeCron)
	if err != nil {
		if ctx.Err() == nil {
			s.log.Error("claim due autonomous tasks", zap.Error(err))
		}
		return
	}
	for _, r := range runs {
		s.sem <- struct{}{}
		s.Runner.start(&r.task, r.exec, r.owner, func() { <-s.sem })
	}
}

// claimedRun is a run this instance claimed.
type claimedRun struct {
	task  models.AutonomousTask
	exec  *models.AutonomousExecution
	owner string
	adv   int // index of the task's advance row
}

// dueTask is a locked due task with the user its runs act as.
type dueTask struct {
	models.AutonomousTask
	Owner *string
}

// claimDue claims up to limit due tasks in one transaction (a fixed number
// of statements however many are due). A task whose team has no owner, or
// whose last fire time is beyond the grace window, only has its next run
// advanced; one with a run still in progress skips this slot.
func (s *Scheduler) claimDue(ctx context.Context, now time.Time, limit int, includeCron bool) ([]claimedRun, error) {
	var runs []claimedRun
	err := s.env.DB.WithContext(ctx).Transaction(func(tx *gorm.DB) error {
		var due []dueTask
		if err := tx.Raw(`SELECT t.*, (SELECT m.user_id FROM team_members m
				WHERE m.team_id = t.team_id AND m.role = ? LIMIT 1) AS owner
			FROM autonomous_tasks t
			WHERE t.enabled AND (
				(? AND t.xian_event IS NULL AND (t.next_run_time IS NULL OR t.next_run_time <= ?))
				OR (t.xian_event IS NOT NULL AND t.xian_pending_prompt IS NOT NULL
					AND NOT EXISTS (SELECT 1 FROM autonomous_executions e
						WHERE e.task_id = t.id AND e.status = 'running' AND e.started_at > ?))
			)
			ORDER BY t.next_run_time NULLS FIRST
			LIMIT ? FOR UPDATE OF t SKIP LOCKED`, models.RoleOwner, includeCron, now, time.Now().Add(-StaleAfter), limit).Scan(&due).Error; err != nil {
			return err
		}
		if len(due) == 0 {
			return nil
		}
		advance := make([]taskAdvance, 0, len(due))
		var execs []*models.AutonomousExecution
		for i := range due {
			t := &due[i]
			owner := ownerOf(t)
			update, e := s.prepareRun(t, owner, now)
			if e != nil {
				execs = append(execs, e)
				runs = append(runs, claimedRun{task: t.AutonomousTask, exec: e, owner: owner, adv: len(advance)})
			}
			advance = append(advance, update)
		}
		started, err := claimExecutions(tx, execs)
		if err != nil {
			return err
		}
		kept := runs[:0]
		for _, r := range runs {
			if !started[r.exec.ID] {
				// A concurrent claim consumes a cron slot but leaves a pending event intact.
				s.log.Warn("task skipped: a previous run is still in progress", zap.String("task", r.task.ID))
				continue
			}
			advance[r.adv].status = models.TaskStatusRunning
			kept = append(kept, r)
		}
		runs = kept
		return advanceTasks(tx, advance)
	})
	if err != nil {
		return nil, err
	}
	return runs, nil
}

// prepareRun advances cron schedules even when a slot is missed. Event
// prompts stay pending until the execution is successfully claimed.
func (s *Scheduler) prepareRun(t *dueTask, owner string, now time.Time) (taskAdvance, *models.AutonomousExecution) {
	update := taskAdvance{id: t.ID}
	if t.XianEvent.Valid {
		if owner == "" || t.XianPendingPrompt == nil {
			return update, nil
		}
		t.Prompt = *t.XianPendingPrompt
		return update, newExecution(&t.AutonomousTask, models.ExecutionTriggerXian, nil)
	}
	sched, err := parseSchedule(t.Cron)
	if err == nil {
		update.next = sched.Next(now)
	}
	if update.next.IsZero() {
		s.log.Warn("task has an unusable cron", zap.String("task", t.ID), zap.String("cron", t.Cron))
		return taskAdvance{t.ID, now.Add(parkFor), models.TaskStatusError}, nil
	}
	if owner == "" {
		s.log.Warn("task skipped: team has no owner", zap.String("task", t.ID))
		return update, nil
	}
	if latestFire(sched, now).IsZero() {
		return update, nil
	}
	return update, newExecution(&t.AutonomousTask, models.ExecutionTriggerCron, nil)
}

// ownerOf returns the user a scheduled run acts as: the team owner ("" for
// none, which includes deleted teams). The local "system" team may have no
// member row: Go does not seed it yet.
func ownerOf(t *dueTask) string {
	if t.Owner != nil {
		return *t.Owner
	}
	if t.TeamID == models.SystemID {
		return models.SystemID
	}
	return ""
}

// latestFire returns the latest fire time within the misfire grace up to
// now, or zero.
func latestFire(sched *cron.SpecSchedule, now time.Time) time.Time {
	var slot time.Time
	for t := sched.Next(now.Add(-misfireGrace - time.Second)); !t.IsZero() && !t.After(now); t = sched.Next(t) {
		slot = t
	}
	return slot
}

// taskAdvance is the new runtime state of a claimed task; an empty status
// keeps the current one.
type taskAdvance struct {
	id     string
	next   time.Time
	status string
}

// advanceTasks writes the runtime state of the claimed tasks in one
// statement. updated_at is left alone: it marks config changes only.
func advanceTasks(tx *gorm.DB, rows []taskAdvance) error {
	if len(rows) == 0 {
		return nil
	}
	var b strings.Builder
	args := make([]any, 0, 3*len(rows))
	b.WriteString(`UPDATE autonomous_tasks AS t SET next_run_time = CASE WHEN t.xian_event IS NULL THEN v.next END,
        xian_pending_prompt = CASE WHEN v.status IS NULL THEN t.xian_pending_prompt END,
        status = COALESCE(v.status, t.status)
		FROM (VALUES `)
	for i, r := range rows {
		if i > 0 {
			b.WriteString(", ")
		}
		b.WriteString("(?::varchar, ?::timestamptz, ?::varchar)")
		args = append(args, r.id, r.next, optional(r.status))
	}
	b.WriteString(") AS v(id, next, status) WHERE t.id = v.id")
	return tx.Exec(b.String(), args...).Error
}

func (s *Scheduler) heartbeat(ctx context.Context) {
	if s.env.Redis == nil {
		return
	}
	if err := s.env.Redis.Set(ctx, heartbeatKey, 1, heartbeatTTL).Err(); err != nil {
		s.log.Warn("autonomous heartbeat", zap.Error(err))
	}
}
