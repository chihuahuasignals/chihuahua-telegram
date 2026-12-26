package org.telegram.messenger;

import android.app.job.JobParameters;
import android.app.job.JobService;

/** Android's way in to ChihuahuaCleaner after the app has left the screen; everything is decided there. */
public class ChihuahuaCleanJob extends JobService {

    @Override
    public boolean onStartJob(JobParameters params) {
        try {
            return ChihuahuaCleaner.onStartJob(this, params);
        } catch (Throwable e) {
            FileLog.e(e);
            return false;
        }
    }

    @Override
    public boolean onStopJob(JobParameters params) {
        return ChihuahuaCleaner.onStopJob(params);
    }
}
