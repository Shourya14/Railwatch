package org.railwatch

import android.content.Context
import androidx.room.*
import androidx.room.migration.Migration
import androidx.sqlite.db.SupportSQLiteDatabase
import kotlinx.coroutines.flow.Flow

@Entity
data class Event(
    @PrimaryKey val id: String,
    val device: String, val sensor: String, val segment: String, val km: String,
    val created: Long, val sequence: Long? = null, val photo: String? = null, val lat: Double? = null,
    val lon: Double? = null, val accuracy: Float? = null, val ready: Boolean = false,
    val attempts: Int = 0, val next: Long = 0, val failure: String? = null,
    val photoPre: String? = null
)

@Dao
interface Events {
    @Insert suspend fun insert(event: Event)
    @Update suspend fun update(event: Event)
    @Delete suspend fun delete(event: Event)
    @Query("SELECT * FROM Event WHERE ready=1 AND next<=:now ORDER BY created LIMIT 1")
    suspend fun due(now: Long): Event?
    @Query("UPDATE Event SET ready=1 WHERE ready=0")
    suspend fun recover()
    @Query("SELECT * FROM Event ORDER BY created")
    suspend fun all(): List<Event>
    @Query("SELECT * FROM Event ORDER BY created")
    fun observe(): Flow<List<Event>>
    @Query("UPDATE Event SET next=0, failure=NULL WHERE ready=1")
    suspend fun retryAll()
}

@Database(entities = [Event::class], version = 2, exportSchema = false)
abstract class Queue : RoomDatabase() {
    abstract fun events(): Events
    companion object {
        @Volatile private var instance: Queue? = null
        fun get(context: Context) = instance ?: synchronized(this) {
            instance ?: Room.databaseBuilder(context.applicationContext, Queue::class.java, "events")
                .addMigrations(object : Migration(1, 2) {
                    override fun migrate(db: SupportSQLiteDatabase) {
                        db.execSQL("ALTER TABLE Event ADD COLUMN photoPre TEXT")
                    }
                }).build().also { instance = it }
        }
    }
}
