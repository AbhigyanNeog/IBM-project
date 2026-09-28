
import { Component } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';

@Component({
  selector: 'app-root',
  standalone: true,
  imports: [CommonModule, FormsModule],
  templateUrl: './app.html',
  styleUrls: ['./app.css']
})
export class AppComponent {
  filter: 'all' | 'passed' | 'failed' = 'all';
  sortAsc = true;

  students = [
    { name: 'Alice', subject: 'Math', grade: 85 },
    { name: 'Bob', subject: 'Physics', grade: 42 },
    { name: 'Charlie', subject: 'Chemistry', grade: 65 },
    { name: 'Diana', subject: 'Biology', grade: 30 }
  ];

  get filteredStudents() {
    let result = [...this.students];
    if (this.filter === 'passed') result = result.filter(s => s.grade >= 50);
    if (this.filter === 'failed') result = result.filter(s => s.grade < 50);
    result.sort((a,b)=> this.sortAsc ? a.grade-b.grade : b.grade-a.grade);
    return result;
  }

  getGradeCategory(grade:number) {
    if (grade >= 75) return 'distinction';
    if (grade >= 50) return 'second';
    return 'fail';
  }
}
